#!/usr/bin/env python3
"""PSRR study on the extracted (v2) layout, following how PSRR is measured in practice.

    cd simulations && python3 psrr_study.py

The standard testbench (tb_psrr) drives VIN from an ideal source at one load
(5 mA, 2 pF). Published LDO measurements (TI SLAA414; Gupta / Rincon-Mora,
TCAS-II; Razavi, SSC Magazine 2019) differ in four ways, each checked here:

  A  load current and output capacitance: PSRR is reported at several loads
     (no load to full load) because the pass device's output resistance and the
     loop bandwidth both move with load; the output capacitor is stated.
  B  the supply path: on silicon the ripple reaches VIN through a bond wire,
     the pad and (on this harness) the slot's power switch, and the slot has
     its own decoupling (552 pF MOS bank). The measurement compares the ripple
     at the package pins (VIN pin vs VOUT pin), so this path is part of the
     result above a few MHz.
  C  the reference: VREF comes from the harness bias generator, whose own
     supply ripple reaches VOUT through the VREF -> VOUT gain (2.74 at low
     frequency). Reported as that transfer function.
  D  amplitude: a real measurement injects a finite ripple (Gupta: 100 mV
     peak-peak); a transient at 100 mVpp confirms the small-signal (AC) result.
  E  layout coupling: which extracted wiring capacitances matter, by removing
     or moving them in the C-only netlist (EAOUT to VSS / VIN, FB to VIN_BIAS).

Results: results_v2_pex_rc_psrr/ (summary.md, plots).
"""
import re
import subprocess

import numpy as np

import run_sims as rs

OUT = rs.HERE / "results_v2_pex_rc_psrr"
WORK = rs.RUN / "psrr_study"
FREQS = [100, 10e3, 100e3, 1e6, 10e6, 100e6]
AC = "ac dec 20 10 100meg"

# chip environment (B): harness power switch = power_stage's pfet_05v0, W 10u x 720, L 0.5u, gate at 0 V
BOND_L, BOND_R, PAD_C = 3e-9, 0.1, 3e-12
SWITCH = "xsw vdd_sw 0 VIN vdd_sw pfet_05v0 L=0.5u W=10u nf=1 m=720"
DECAP = "xdc 0 VIN 0 0 nfet_06v0 w=40u l=8u m=808"


def base(pex):
    rs.PEX, rs.PEX_DIR = pex, rs.HERE.parent / "layout" / "pex"
    return rs.netlist("tb_psrr").read_text()


def control(lines):
    return "\n.control\n" + "\n".join(lines) + "\n.endc\n"


def run(name, text):
    WORK.mkdir(parents=True, exist_ok=True)
    f = WORK / f"{name}.spice"
    f.write_text(text)
    p = subprocess.run([rs.NGSPICE, "-b", f.name], cwd=WORK, capture_output=True, text=True)
    log = p.stdout + p.stderr
    if re.search(r"(?m)^(Error|ERROR)|fatal error", log):
        raise RuntimeError(f"{name}: ngspice error\n{log[-1500:]}")
    return log


def with_control(text, ctrl):
    """Replace the testbench's .control block."""
    return re.sub(r"(?ms)^\.control.*?^\.endc\s*$", ctrl.strip(), text)


def psrr_curve(name, text, num="v(vout)", den="v(vin)"):
    ctrl = control([AC, f"let p = -db({num}/{den})", f"wrdata {name}.txt p"])
    run(name, with_control(text, ctrl))
    d = np.loadtxt(WORK / f"{name}.txt")
    return d[:, 0], d[:, 1]


def at(f, p, x):
    return float(np.interp(np.log10(x), np.log10(f), p))


def set_load(text, i_load, c_load):
    text = re.sub(r"(?m)^Iload VOUT 0 \S+", f"Iload VOUT 0 {i_load}", text)
    return re.sub(r"(?m)^CL VOUT 0 \S+", f"CL VOUT 0 {c_load}", text)


def chip_env(text, decap=True):
    """Ripple source at the VIN package pin; bond wire, pad, harness switch, decaps on chip.
    VOUT: on-chip node -> pad -> bond wire -> VOUT package pin (load + 10 pF probe there).
    VSS: bond wire to the board ground."""
    text = text.replace("x1 VIN VREF EN VOUT FB_BUF EAOUT_BUF 0 ldo",
                        "x1 VIN VREF EN VOUT FB_BUF EAOUT_BUF vss_chip ldo")
    text = text.replace("Vvin VIN 0 DC 5 AC 1", "Vvin vin_pin 0 DC 5 AC 1")
    text = text.replace("Iload VOUT 0", "Iload vout_pin 0").replace("CL VOUT 0 2p", "CL vout_pin 0 10p")
    extra = [f"Lb1 vin_pin vb1 {BOND_L}", f"Rb1 vb1 vdd_pad {BOND_R}", f"Cp1 vdd_pad 0 {PAD_C}",
             "Rsw_in vdd_pad vdd_sw 0.01", SWITCH,
             f"Cp2 VOUT vss_chip {PAD_C}", f"Lb2 VOUT vb2 {BOND_L}", f"Rb2 vb2 vout_pin {BOND_R}",
             f"Lb3 vss_chip vb3 {BOND_L}", f"Rb3 vb3 0 {BOND_R}"]
    if decap:
        extra.append(DECAP.replace("xdc 0 VIN 0 0", "xdc vss_chip VIN vss_chip vss_chip"))
    return text.replace("**** begin user architecture code", "\n".join(extra) + "\n**** begin user architecture code")


def edit_caps(pex_text, nets_a, nets_b, mode):
    """mode 'remove': drop caps between nets_a and nets_b; or ('move', net): reconnect them to net."""
    out = []
    for line in pex_text.splitlines():
        f = line.split()
        if f and f[0][0] in "Cc" and len(f) >= 4:
            a, b = f[1], f[2]
            if (a in nets_a and b in nets_b) or (b in nets_a and a in nets_b):
                if mode == "remove":
                    continue
                keep = a if a in nets_a else b
                line = f"{f[0]} {keep} {mode[1]} {' '.join(f[3:])}"
        out.append(line)
    return "\n".join(out) + "\n"


def main():
    OUT.mkdir(exist_ok=True)
    rc = base("rc")
    rows, curves = [], {}

    # A: load current and output capacitance
    for il in ["0", "100u", "1m", "5m", "10m"]:
        f, p = psrr_curve(f"load_{il}", set_load(rc, il, "2p"))
        curves[f"A {il}A, 2 pF"] = (f, p)
    t = set_load(rc, "0", "2p").replace("Iload VOUT 0 0", "RL VOUT 0 660")    # 5 mA as a resistor
    curves["A 5mA as 660 Ohm resistor, 2 pF"] = psrr_curve("load_r660", t)
    curves["A 5mA as 660 Ohm resistor, 100pF"] = psrr_curve("load_r660_100p", t.replace("CL VOUT 0 2p", "CL VOUT 0 100p"))
    for cl in ["20p", "100p"]:
        f, p = psrr_curve(f"cl_{cl}", set_load(rc, "5m", cl))
        curves[f"A 5mA, {cl}F"] = (f, p)

    # B: chip environment (VIN pin -> VOUT pin), with and without the slot's decap bank
    env = chip_env(set_load(rc, "5m", "2p"))
    f, p = psrr_curve("chip_env", env, "v(vout_pin)", "v(vin_pin)")
    curves["B chip, with 552 pF decap"] = (f, p)
    f, p = psrr_curve("chip_env_nodecap", chip_env(set_load(rc, "5m", "2p"), decap=False),
                      "v(vout_pin)", "v(vin_pin)")
    curves["B chip, no decap"] = (f, p)
    f, p = psrr_curve("chip_env_vinnode", env, "v(vin)", "v(vin_pin)")
    curves["B ripple reaching the block's VIN"] = (f, -p)          # gain, dB

    # C: VREF -> VOUT (ripple on the harness bias)
    t = rc.replace("Vvin VIN 0 DC 5 AC 1", "Vvin VIN 0 DC 5").replace("Vvref VREF 0 1.2", "Vvref VREF 0 DC 1.2 AC 1")
    f, p = psrr_curve("vref_gain", t, "v(vout)", "v(vref)")
    curves["C VREF -> VOUT gain"] = (f, -p)

    # D: large-signal check, 100 mVpp sine on VIN at 5 mA
    tran = []
    for fr in [1e3, 100e3, 1e6]:
        t = rc.replace("Vvin VIN 0 DC 5 AC 1", f"Vvin VIN 0 DC 5 SIN(5 0.05 {fr})")
        per = 1 / fr
        ctrl = control([f"tran {per / 200} {12 * per} {6 * per}",
                        f"meas tran vmax max v(vout) from={8 * per} to={12 * per}",
                        f"meas tran vmin min v(vout) from={8 * per} to={12 * per}",
                        "echo RESULT pp $&vmax $&vmin"])
        log = run(f"tran_{int(fr)}", with_control(t, ctrl))
        vmax, vmin = map(float, re.search(r"RESULT pp (\S+) (\S+)", log).groups())
        tran.append((fr, (vmax - vmin) * 1e3, -20 * np.log10((vmax - vmin) / 0.1)))

    # E: layout coupling (C-only netlist)
    pexc = rs.HERE.parent / "layout" / "pex" / "ldo_pex_c.spice"
    orig = pexc.read_text()
    cbase = base("c")
    variants = {"as extracted": orig,
                "EAOUT-VSS wiring cap removed": edit_caps(orig, {"EAOUT"}, {"VSS"}, "remove"),
                "EAOUT-VSS wiring cap moved to VIN": edit_caps(orig, {"EAOUT"}, {"VSS"}, ("move", "VIN")),
                "EAOUT-VIN wiring cap removed": edit_caps(orig, {"EAOUT"}, {"VIN"}, "remove"),
                "FB-VIN_BIAS cap removed": edit_caps(orig, {"FB"}, {"VIN_BIAS"}, "remove")}
    coup = []
    alt = WORK / "ldo_pex_c_edit.spice"
    WORK.mkdir(parents=True, exist_ok=True)
    for k, txt in variants.items():
        alt.write_text(txt)
        f, p = psrr_curve("coup", cbase.replace(str(pexc), str(alt)))
        coup.append((k, [at(f, p, x) for x in FREQS]))

    # ---- report
    hdr = "| " + " | ".join(f"{x:g} Hz".replace("000000 Hz", " MHz").replace("000 Hz", " kHz") for x in FREQS) + " |"
    sep = "|---" * (len(FREQS) + 1) + "|"
    L = ["# PSRR study (post-layout, RC-extracted v2 netlist)", "",
         "Generated by `simulations/psrr_study.py`. Typical corner, 27 C, VIN = 5 V, VREF = 1.2 V. "
         "PSRR in dB (higher is better); \"gain\" rows are in dB (lower is better).", "",
         "## A. Load current and output capacitance (ideal VIN source, as tb_psrr)", "",
         "| Condition " + hdr, sep]
    for k, (f, p) in curves.items():
        if k.startswith("A"):
            L.append(f"| {k[2:]} | " + " | ".join(f"{at(f, p, x):.1f}" for x in FREQS) + " |")
    L += ["", "## B. On the chip: ripple at the VIN package pin, output at the VOUT package pin", "",
          f"Bond wires {BOND_L * 1e9:.0f} nH / {BOND_R} Ohm on VIN, VOUT and VSS, {PAD_C * 1e12:.0f} pF pads, "
          "the harness's slot power switch (pfet_05v0 W 10u x 720, L 0.5u, on), 5 mA load and a 10 pF probe at "
          "the VOUT pin.", "",
          "| Condition " + hdr, sep]
    f0, p0 = curves["A 5mA, 2 pF"]
    L.append("| ideal source (tb_psrr) | " + " | ".join(f"{at(f0, p0, x):.1f}" for x in FREQS) + " |")
    for k, (f, p) in curves.items():
        if k.startswith("B"):
            L.append(f"| {k[2:]} | " + " | ".join(f"{at(f, p, x):.1f}" for x in FREQS) + " |")
    f, p = curves["C VREF -> VOUT gain"]
    L += ["", "## C. Ripple on VREF (the harness bias) reaches VOUT amplified", "",
          "| Transfer " + hdr, sep,
          "| VREF -> VOUT gain (dB) | " + " | ".join(f"{at(f, p, x):.1f}" for x in FREQS) + " |", "",
          "The LDO cannot reject ripple on its reference: whatever the harness bias generator lets through "
          "from its own supply appears at VOUT about 8.8 dB larger at low frequency.",
          "", "## D. Large-signal check: 100 mV peak-peak sine on VIN, 5 mA", "",
          "| Frequency | VOUT ripple (mV pp) | PSRR from transient (dB) | PSRR from AC (dB) |", "|---|---|---|---|"]
    for fr, pp, ps in tran:
        L.append(f"| {fr:g} Hz | {pp:.3f} | {ps:.1f} | {at(f0, p0, fr):.1f} |")
    L += ["", "## E. Which layout coupling capacitances matter (C-only extracted netlist, ideal source, 5 mA)", "",
          "| Netlist " + hdr, sep]
    for k, v in coup:
        L.append(f"| {k} | " + " | ".join(f"{x:.1f}" for x in v) + " |")
    L += ["", "![PSRR vs load](psrr_load.png)", "![chip environment](psrr_chip.png)"]
    (OUT / "summary.md").write_text("\n".join(L) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4.6))
    for k, (f, p) in curves.items():
        if k.startswith("A"):
            ax.semilogx(f, p, lw=1.6, ls=":" if "Ohm" in k else ("--" if "pF" in k and "2 pF" not in k else "-"), label=k[2:])
    ax.set(xlabel="Frequency (Hz)", ylabel="PSRR (dB)", title="PSRR vs load current and output capacitance (RC-extracted)")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "psrr_load.png", dpi=130)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    ax.semilogx(f0, p0, lw=1.6, color="black", label="ideal source (tb_psrr)")
    for k, (f, p) in curves.items():
        if k.startswith("B") and "reaching" not in k:
            ax.semilogx(f, p, lw=1.6, label=k[2:])
    ax.set(xlabel="Frequency (Hz)", ylabel="PSRR (dB)",
           title="PSRR at the package pins: bond wires, pads, harness switch, decap bank")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "psrr_chip.png", dpi=130)
    plt.close(fig)
    print((OUT / "summary.md").read_text())


if __name__ == "__main__":
    main()
