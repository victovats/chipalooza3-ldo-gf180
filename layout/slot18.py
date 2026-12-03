#!/usr/bin/env python3
"""Chipalooza #3 slot 18: the LDO block in the slot, wired to the harness pins, plus a
MOS decoupling-capacitor bank (VIN to VSS) in all the remaining space.

    cd layout && python3 slot18.py          # build, then KLayout DRC + LVS

Output: ../gds/slot_18.gds (top cell slot_18, the name the harness looks for),
slot_18.mag, lvs/slot_18_* reports, ../netlist/schematic/slot_18.spice (the
slot-level reference netlist: the LDO plus the decaps).

Slot 18 (1274.27 x 412.71 um, pins from harness_slot_pins.json): power on the
right edge (vdd_5v0 / vss_5v0, metal5), shared signals on the right edge
(enable, vbias, analog_bus0, metal3), two dedicated analog pads on the left
edge (s18_an[0], s18_an[1], metal3).

Pin assignment:
    VIN       <- vdd_5v0       (5 V supply)
    VSS       <- vss_5v0
    EN        <- enable        (3.3 V logic, level-shifted inside the block)
    VREF      <- vbias         (harness voltage bias, 1.2 V)
    VOUT      -> s18_an[1]     (dedicated pad: the 10 mA output)
    FB_BUF    -> s18_an[0]     (dedicated pad)
    EAOUT_BUF -> analog_bus0   (shared analog line)

Floorplan (slot coordinates, um):
  * LDO block mirrored left-right (VOUT side to the left pads) at the left edge,
    y 31.6 - 153.0. VOUT leaves on metal5 straight into s18_an[1] (left edge).
  * Signal channel, y 165 - 212, the full slot width: EN, VREF, FB_BUF and
    EAOUT_BUF on metal3, a VSS guard track between every pair of signals,
    a VSS metal4 plane over the whole channel (no decaps under it). The VIN
    metal5 sheet passes over this plane, so no signal sees VIN directly.
  * Decap bank: two fields of identical tiles, under the VIN metal5 sheet and the
    VSS metal5 buses (lower: right of the block; upper: above the channel).
    Tile = one nfet_06v0, W 40 um x L 8 um x 4 fingers (1280 um^2 of gate, about
    2.9 pF at 5 V), gate = VIN, source / drain / bulk ring = VSS. Each tile has a
    VSS metal4 strap and a VIN metal4 strap running its full height, so the
    tiles of a column form continuous metal4 columns; the metal5 sheet / buses
    tie the columns together (a VIN / VSS mesh).
"""
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_layout as bl  # noqa: E402
import report_summary  # noqa: E402
from route_v2 import DRC_DECK, DENSITY, Painter  # noqa: E402

TOP = "slot_18"
BLOCK = "ldo_v2"
TILE = "slot18_decap"
DEV = {"type": "nmos", "w": 40, "l": 8, "nf": 4, "v5": False}   # nfet_06v0
DEV_CELL = bl.gl_cell(DEV)                                         # gl_nmos_40x8_4
GDS_OUT = bl.REPO / "gds" / f"{TOP}.gds"
SCH_OUT = bl.REPO / "netlist" / "schematic" / f"{TOP}.spice"
SLOT = json.loads((HERE / "harness_slot_pins.json").read_text())
PINS = SLOT["slots"]["18"]
SX, SY = SLOT["slot_size"]
PIN = {p["name"]: p for p in PINS}

# LDO port -> slot pin
CONNECT = {"VIN": "vdd_5v0", "VSS": "vss_5v0", "EN": "enable", "VREF": "vbias",
           "VOUT": "s18_an[1]", "FB_BUF": "s18_an[0]", "EAOUT_BUF": "analog_bus0"}



def _block():
    """Geometry of the routed block (ldo_v2.gds, own coordinates): outline, the metal5 rails
    and VOUT bus, and the metal of the pins the slot wiring lands on."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(str(HERE / f"{BLOCK}.gds"))
    top = ly.cell(BLOCK)
    d = ly.dbu

    def shapes(layer):
        return db.Region(top.begin_shapes_rec(ly.find_layer(layer, 0))).merged()

    def label(name, layer):
        for s in top.shapes(ly.find_layer(layer, 10)).each():
            if s.is_text() and s.text_string == name:
                return s.text_dpos
        raise KeyError(name)

    def under(name, layer):                    # bbox of the metal under a pin label
        p = label(name, layer)
        pt = db.Point(round(p.x / d), round(p.y / d))
        b = next(x.bbox() for x in shapes(layer).each() if x.bbox().contains(pt))
        return b.left * d, b.bottom * d, b.right * d, b.top * d

    b = top.dbbox()
    return {"bbox": (b.left, b.bottom, b.right, b.top),
            "vss": under("VSS", 81), "vin": under("VIN", 81), "vout": under("VOUT", 46),
            "vout_bus": next((x.bbox().left * d, x.bbox().bottom * d, x.bbox().right * d, x.bbox().top * d)
                             for x in shapes(81).each()
                             if x.bbox().contains(db.Point(round(label("VOUT", 46).x / d) - 500,
                                                           round(label("VOUT", 46).y / d)))),
            "en": under("EN", 42), "vref": under("VREF", 42),
            "fb_buf_y": label("FB_BUF", 46).y, "eaout_buf_y": label("EAOUT_BUF", 46).y}


BLK = _block()
# block placement: mirrored left-right; block x' = MX - x, y' = y + OY
BBOX = BLK["bbox"]                             # ldo_v2 bounding box (own coordinates)
OX, OY = 13.2, 40.0
MX = OX + BBOX[0] + BBOX[2]
BRE = MX - BBOX[0]                             # the block's right edge in the slot


VR_X = MX - (BLK["vref"][0] + BLK["vref"][2]) / 2   # VREF leaves the block's top edge here (slot x)


def bx(x):
    return MX - x


# tile: device bounding box incl. its DUALGATE margin; tiles abut
TW, TH = 39.55, 47.09
VSS_STRAP = (-19.6, -17.2)                     # metal4 strap x range (tile coordinates)
VIN_STRAP = (13.6, 16.3)
LOWER = dict(x0=BRE + 16.9, y0=5.0, nx=26, ny=3)    # right of the block, below the channel
UPPER = dict(x0=14.0, y0=214.0, nx=31, ny=4)   # above the channel
CH_LO, CH_HI = 165.0, 212.0                    # signal channel (metal4 VSS plane)
FIELD_X1 = 1262.0                              # right end of the VIN sheet / decap fields
VIN_SHEET_Y = (145.575, 352.985)               # bottom = the block's VIN rail, top = vdd_5v0 pin
VSS_BOT = (2.0, 25.0)
VSS_TOP = (372.5, 400.5)
VREF_GAP = VR_X + 2.0                          # first stripe above the block starts right of VREF's metal4 jump


def _stripes(ya, yb, hmax=28.0, gap=3.0):
    n = int((yb - ya + gap) // (hmax + gap)) + (1 if (yb - ya + gap) % (hmax + gap) else 0)
    h = (yb - ya - (n - 1) * gap) / n
    return [(round(ya + k * (h + gap), 3), round(ya + k * (h + gap) + h, 3)) for k in range(n)]


# VIN metal5: the block's VIN rail extended right (6 um), then stripes from above the block
# (clear of its VOUT sense line) up to the vdd_5v0 pin
VIN_STRIPES = [(BLK["vin"][1] + OY, BLK["vin"][3] + OY)] + _stripes(BBOX[3] + OY + 1.5, 352.985)
# channel tracks (metal3): y of each signal, chosen to run straight into its pin
Y_EN, Y_VREF, Y_FB, Y_EA = 172.86, 178.225, 190.0, 204.8
GUARDS = [(168.5, VR_X + 1.5), (175.55, VR_X + 1.5), (184.0, 10.0), (197.4, 10.0), (209.5, 10.0)]  # (y, x start):
# the two guards below the VREF track start right of VREF's riser
X_LANE = {"FB_BUF": BRE + 3.0, "EN": BRE + 6.0, "EAOUT_BUF": BRE + 9.0}   # metal2 risers right of the block


def tiles(f):
    for i in range(f["nx"]):
        for j in range(f["ny"]):
            yield f["x0"] + TW / 2 + i * TW, f["y0"] + TH / 2 + j * TH


def gen_device():
    """The decap transistor, from gLayout like every other transistor in the block."""
    if (bl.MAG / f"{DEV_CELL}.mag").exists():
        return
    (bl.GL / "_spec_slot.json").write_text(json.dumps({DEV_CELL: DEV}))
    p = subprocess.run([bl.GLPY, str(HERE / "gl_devices.py"), str(bl.GL / "_spec_slot.json"), str(bl.GL)],
                       capture_output=True, text=True)
    (bl.GL / "_spec_slot.json").unlink()
    if f"GL {DEV_CELL}" not in p.stdout:
        sys.exit(f"gLayout failed\n{p.stdout[-1500:]}{p.stderr[-3000:]}")
    (bl.MAG / "_gds.tcl").write_text(f"gds read ../gl/{DEV_CELL}.gds\nwriteall force\nquit -noprompt\n")
    bl.run_magic("_gds.tcl", bl.MAG)
    (bl.MAG / "_gds.tcl").unlink()


def paint_tcl(P):
    t = []
    for layer in ["metal1", "metal2", "metal3", "metal4", "metal5", "via1", "via2", "via3", "via4"]:
        for r in P.L.paint.get(layer, []):
            t += [f"box values {r[0]} {r[1]} {r[2]} {r[3]}", f"paint {layer}"]
    return t


def make_tile():
    """Decap tile: the transistor plus its VSS / VIN straps (tile coordinates, centred)."""
    P = Painter()
    # gLayout bars (metal2): S 20.145-20.645, D 20.945-21.445, bulk ring top 21.835-22.335
    # (all VSS); gate -21.445..-20.945 (VIN); bulk ring bottom -22.335..-21.835
    P.rect("metal3", -TW / 2, 19.945, TW / 2, 22.535)              # VSS strap, abuts the next tile
    P.rect("via2", -17.1, 20.245, 17.1, 20.545)                    # source bar
    P.rect("via2", -17.1, 21.045, 17.1, 21.345)                    # drain bar
    P.rect("via2", -18.3, 21.935, 18.3, 22.235)                    # bulk ring
    P.rect("metal3", -16.84, -21.6, 16.84, -20.79)                 # VIN strap
    P.rect("via2", -16.6, -21.345, 16.6, -21.045)                  # gate bar
    P.rect("metal4", VSS_STRAP[0], -TH / 2, VSS_STRAP[1], TH / 2)  # full-height column pieces
    P.rect("metal4", VIN_STRAP[0], -TH / 2, VIN_STRAP[1], TH / 2)
    P.rect("via3", VSS_STRAP[0] + 0.1, 20.1, VSS_STRAP[1] - 0.1, 22.4)
    P.rect("via3", VIN_STRAP[0] + 0.1, -21.5, VIN_STRAP[1] - 0.1, -20.9)
    u = bl.um
    hdr = ["magic", f"tech {bl.PDK}", "magscale 1 10", "timestamp 0",
           f"use {DEV_CELL}  {DEV_CELL}_0", "timestamp 0", "transform 1 0 0 0 1 0",
           f"box {u(-TW / 2)} {u(-TH / 2)} {u(TW / 2)} {u(TH / 2)}", "<< end >>"]
    (bl.MAG / f"{TILE}.mag").write_text("\n".join(hdr) + "\n")
    t = [f"load {TILE}", "snap internal"] + paint_tcl(P) + ["save", "quit -noprompt"]
    (bl.MAG / "_tile.tcl").write_text("\n".join(t) + "\n")
    bl.run_magic("_tile.tcl", bl.MAG)
    (bl.MAG / "_tile.tcl").unlink()


def route():
    P = Painter()
    pins = []
    # ---- harness pins: the wrapper's pin shapes, labelled, all of them ports
    for p in PINS:
        layer = {"metal3": "metal3", "metal5": "metal5"}[p["layer"]]
        P.rect(layer, *p["box"])
        pins.append((p["name"], layer, p["box"]))

    # ---- VOUT: block VOUT bus (metal5, left edge after mirroring) -> s18_an[1]
    an1 = PIN["s18_an[1]"]["box"]
    v = BLK["vout_bus"]
    vb = (bx(v[2]), v[1] + OY, bx(v[0]), v[3] + OY)                # VOUT bus, slot coordinates
    P.rect("metal5", 3.0, vb[1], vb[0] + 1.0, vb[3])
    P.rect("metal5", 3.0, 84.0, 13.0, vb[3])
    P.rect("metal4", 3.0, 84.0, 13.0, 122.0)
    P.rect("metal3", an1[0], 80.0, 13.0, 122.0)
    P.rect("via4", 4.0, 104.0, 12.0, 121.0)
    P.rect("via3", 4.0, 85.0, 12.0, 102.0)

    # ---- VSS: bottom bus + under the block onto its VSS rail; top bus on vss_5v0
    # (metal5 wider than 30 um in both directions would need slots: MSLOT5.1; every metal5
    #  area here is a stripe or comb of at most 28 um)
    P.rect("metal5", 14.0, VSS_BOT[0], FIELD_X1, VSS_BOT[1])
    vss = BLK["vss"]
    x = bx(vss[2]) + 0.5
    while x + 20.0 <= bx(vss[0]):                                   # teeth up onto the block's VSS rail
        P.rect("metal5", x, VSS_BOT[0], x + 20.0, vss[1] + OY + 0.2)
        x += 23.0
    P.rect("metal5", 14.0, VSS_TOP[0], FIELD_X1, VSS_TOP[1])
    vss = PIN["vss_5v0"]["box"]
    P.rect("metal5", FIELD_X1 - 1.0, vss[1], SX - 0.02, vss[3])

    # ---- VIN: the metal5 sheet from the block's VIN rail up to the vdd_5v0 pin
    for i, (ya, yb) in enumerate(VIN_STRIPES):
        xa = bx(BLK["vin"][0]) - 0.9 if i == 0 else (VREF_GAP if i == 1 else 14.0)
        P.rect("metal5", xa, ya, FIELD_X1, yb)
    for x in range(240, int(FIELD_X1) - 10, 100):                 # 10 um bars join the stripes
        P.rect("metal5", x, VIN_STRIPES[1][0], x + 10.0, VIN_STRIPES[-1][1])
    vdd = PIN["vdd_5v0"]["box"]
    P.rect("metal5", FIELD_X1 - 1.0, vdd[1], SX - 0.02, vdd[3])

    # ---- channel: VSS metal4 plane (+ over the block top and the riser lane)
    P.rect("metal4", 3.0, CH_LO, 1268.0, CH_HI)
    vr_x = (bx(BLK["vref"][2]) + bx(BLK["vref"][0])) / 2
    y_sh = BBOX[3] + OY + 0.6
    P.rect("metal4", 3.0, y_sh, vr_x - 1.6, CH_LO)
    P.rect("metal4", vr_x + 1.6, y_sh, BRE + 16.4, CH_LO)
    P.rect("metal4", BRE + 0.5, 140.0, BRE + 16.4, CH_LO)
    for y, x0 in GUARDS:                                            # VSS guard tracks, metal3
        P.h("metal3", y, x0, 1268.0, w=1.0)
        x = x0 + 2.0
        while x < 1266.0:
            P.rect("via3", x - 0.3, y - 0.3, x + 0.3, y + 0.3)
            x += 20.0
    edge = SX - 0.02
    # EN: block pin (bottom) -> down, right under the block -> riser -> track -> enable
    en_x = (bx(BLK["en"][2]) + bx(BLK["en"][0])) / 2
    P.v("metal3", en_x, BLK["en"][1] + OY + 0.5, 28.0, w=0.5)                  # short metal3 stub, then metal4
    P.via(3, 4, en_x, 28.0)                                        # (antenna: the long metal3 track
    P.h("metal4", 28.0, en_x, X_LANE["EN"], w=0.5)                 #  joins the gate only through metal4)
    P.via(2, 4, X_LANE["EN"], 28.0)
    P.v("metal2", X_LANE["EN"], 28.0, Y_EN)
    P.via(2, 3, X_LANE["EN"], Y_EN)
    P.h("metal3", Y_EN, X_LANE["EN"], 1268.0, w=0.5)
    en = PIN["enable"]["box"]
    P.rect("metal3", 1267.75, en[1], edge, en[3])                  # pin-width end (clk / reset are 0.3 um away)
    # VREF: block pin (top) straight up into its track -> vbias
    vr_x = (bx(BLK["vref"][2]) + bx(BLK["vref"][0])) / 2
    P.v("metal3", vr_x, BLK["vref"][3] + OY - 0.3, 155.3)                 # block pin ... metal4 jump ... track:
    P.via(3, 4, vr_x, 155.3)                                       # the long metal3 track is not on the
    P.v("metal4", vr_x, 155.3, 162.5)                              # input-pair gates while metal3 is
    P.via(3, 4, vr_x, 162.5)                                       # etched (antenna rule ANT.16)
    P.v("metal3", vr_x, 162.5, Y_VREF)
    P.h("metal3", Y_VREF, vr_x, edge - 0.25, w=0.5)
    # FB_BUF / EAOUT_BUF: block metal4 stubs (right edge) -> metal2 risers -> tracks
    for net, y_stub, y_trk in (("FB_BUF", BLK["fb_buf_y"] + OY, Y_FB), ("EAOUT_BUF", BLK["eaout_buf_y"] + OY, Y_EA)):
        xr = X_LANE[net]
        P.h("metal4", y_stub, BRE - 0.2, xr)
        P.via(2, 4, xr, y_stub)
        P.v("metal2", xr, y_stub, y_trk)
        P.via(2, 3, xr, y_trk)
    P.h("metal3", Y_EA, X_LANE["EAOUT_BUF"], edge - 0.25, w=0.5)
    # FB_BUF goes left along the channel and up the left edge into s18_an[0]
    an0 = PIN["s18_an[0]"]["box"]
    P.h("metal3", Y_FB, 6.0, X_LANE["FB_BUF"], w=0.5)
    P.v("metal3", 6.0, Y_FB, an0[1] + 2.0, w=0.5)
    P.rect("metal3", an0[0], an0[1] + 1.0, 8.0, an0[3] - 1.0)

    # ---- decap columns: extensions and via4 onto the metal5 sheet / buses
    for cx, cy in tiles(LOWER):
        top = LOWER["y0"] + LOWER["ny"] * TH
        if cy == LOWER["y0"] + TH / 2:                              # bottom row: VSS bus
            P.rect("via4", cx + VSS_STRAP[0] + 0.2, VSS_BOT[0] + 4.0, cx + VSS_STRAP[1] - 0.2, VSS_BOT[1] - 0.5)
        if cy == top - TH / 2:                                      # top row: run up to the sheet / plane
            P.rect("metal4", cx + VIN_STRAP[0], top - 0.5, cx + VIN_STRAP[1], 160.0)
            P.rect("via4", cx + VIN_STRAP[0] + 0.2, 146.1, cx + VIN_STRAP[1] - 0.2, 151.05)
            ya = VIN_STRIPES[1][0] + 0.5
            P.rect("via4", cx + VIN_STRAP[0] + 0.2, ya, cx + VIN_STRAP[1] - 0.2, 159.5)
            P.rect("metal4", cx + VSS_STRAP[0], top - 0.5, cx + VSS_STRAP[1], CH_LO + 0.5)
    for cx, cy in tiles(UPPER):
        if cy == UPPER["y0"] + TH / 2:                              # bottom row: VSS columns onto the plane
            P.rect("metal4", cx + VSS_STRAP[0], CH_HI - 0.5, cx + VSS_STRAP[1], UPPER["y0"] + 0.5)
        for ya, yb in VIN_STRIPES[1:]:                              # VIN column -> every stripe above it
            a, b = max(cy - TH / 2 + 1.0, ya + 0.5), min(cy + TH / 2 - 1.0, yb - 0.5)
            if b - a > 1.0:
                P.rect("via4", cx + VIN_STRAP[0] + 0.2, a, cx + VIN_STRAP[1] - 0.2, b)
        if cy > VIN_SHEET_Y[1]:                                     # row under the VSS bus
            ya, yb = max(cy - TH / 2 + 1.0, VSS_TOP[0] + 1.0), min(cy + TH / 2 - 1.0, VSS_TOP[1] - 1.0)
            assert yb - ya > 10.0, "top row is not under the VSS bus"
            P.rect("via4", cx + VSS_STRAP[0] + 0.2, ya, cx + VSS_STRAP[1] - 0.2, yb)
    return P, pins


def write(P, pins):
    u = bl.um
    b = BBOX
    uses = [f"use {BLOCK}  ldo", "timestamp 0", f"transform -1 0 {u(MX)} 0 1 {u(OY)}",
            f"box {u(b[0])} {u(b[1])} {u(b[2])} {u(b[3])}"]
    for name, f in (("dcap_lo", LOWER), ("dcap_hi", UPPER)):
        uses += [f"use {TILE}  {name}",
                 f"array 0 {f['nx'] - 1} {u(TW)} 0 {f['ny'] - 1} {u(TH)}", "timestamp 0",
                 f"transform 1 0 {u(f['x0'] + TW / 2)} 0 1 {u(f['y0'] + TH / 2)}",
                 f"box {u(-TW / 2)} {u(-TH / 2)} {u(TW / 2)} {u(TH / 2)}"]
    hdr = ["magic", f"tech {bl.PDK}", "magscale 1 10", "timestamp 0"]
    (HERE / f"{TOP}.mag").write_text("\n".join(hdr + uses + ["<< end >>"]) + "\n")
    t = ["addpath mag", f"load {TOP}", "snap internal"] + paint_tcl(P)
    # boundary (the wrapper's own 0/0 shape is drawn by the harness)
    for i, (net, layer, r) in enumerate(pins, 1):
        t += [f"box values {u(r[0])} {u(r[1])} {u(r[2])} {u(r[3])}", f"label {{{net}}} c {layer}", f"port make {i}"]
    GDS_OUT.parent.mkdir(exist_ok=True)
    t += ["select top cell", "save", f"gds write {GDS_OUT}",
          "extract unique", "extract all", "ext2spice lvs", "ext2spice hierarchy off",
          f"ext2spice -o lvs/{TOP}_lay.spice", "quit -noprompt"]
    (HERE / "_slot.tcl").write_text("\n".join(t) + "\n")
    out = bl.run_magic("_slot.tcl", HERE)
    (HERE / "_slot.tcl").unlink()
    for f in list(HERE.glob("*.ext")) + list(bl.MAG.glob("*.ext")):
        f.unlink()
    if not GDS_OUT.exists():
        sys.exit(out[-3000:])
    return out


def schematic():
    """Slot-level reference netlist: the LDO (schematic netlist) plus the decap bank."""
    n_tiles = LOWER["nx"] * LOWER["ny"] + UPPER["nx"] * UPPER["ny"]
    ports = [p["name"] for p in PINS]
    ldo = bl.SCH_NETLIST.read_text()
    m = re.search(r"(?m)^\.subckt ldo (.*)$", ldo)
    order = m.group(1).split()
    conn = [CONNECT[p] for p in order]
    lines = [f"* {TOP}: Chipalooza #3 slot 18 = LDO + MOS decoupling bank (generated by layout/slot18.py)",
             f"* {n_tiles} decap tiles, each nfet_06v0 W=40u L=8u x 4 fingers, gate = VIN, S/D/B = VSS", "",
             f".subckt {TOP} {' '.join(ports)}",
             f"xldo {' '.join(conn)} ldo"]
    k = 0
    for _ in range(n_tiles):
        for _f in range(DEV["nf"]):
            k += 1
            lines.append(f"xdc{k} vss_5v0 vdd_5v0 vss_5v0 vss_5v0 nfet_06v0 w={DEV['w']}u l={DEV['l']}u")
    lines += [".ends", ""]
    SCH_OUT.write_text("\n".join(lines) + "\n" + ldo)
    return n_tiles


def lvs():
    src = HERE / "lvs" / f"{TOP}_lay.spice"
    text = src.read_text().replace("\n+", " ")
    out, n = [], 0
    for line in text.splitlines():
        f = line.split()
        if f and f[0].upper().startswith("X") and len(f) > 5:
            mos = re.match(r"[np]fet_0[356]v0$", f[5])
            res_ = f[4].startswith("ppolyf") and len({f[1], f[2], f[3]}) == 1
            if (mos and (len({f[1], f[2], f[3], f[4]}) == 1 or f[2] == f[4])) or res_:
                n += 1
                continue
        out.append(line)
    body = [l for l in out if l.strip() and not l.startswith(("*", ".end", ".subckt", ".ends"))]
    ports = " ".join(p["name"] for p in PINS)
    (HERE / "lvs" / f"{TOP}_lvs.spice").write_text(f".subckt {TOP} {ports}\n" + "\n".join(body) + "\n.ends\n")
    subprocess.run([bl.NETGEN, "-batch", "lvs", f"{TOP}_lvs.spice {TOP}", f"{SCH_OUT} {TOP}",
                    bl.NETGEN_SETUP, f"{TOP}.out"], cwd=HERE / "lvs", capture_output=True, text=True)
    res = (HERE / "lvs" / f"{TOP}.out").read_text()
    ok = ("Circuits match uniquely" in res or "Netlists match uniquely" in res) \
        and "property errors" not in res.lower()
    return n, ok, [l.strip() for l in res.splitlines() if "match" in l.lower()][-3:]


def drc():
    import collections
    rep = HERE / "lvs" / f"{TOP}.lyrdb"
    subprocess.run(["/foss/tools/klayout/klayout", "-b", "-r", DRC_DECK, "-rd", f"input={GDS_OUT}",
                    "-rd", f"report={rep}", "-rd", "variant=gf180mcuD", "-rd", "run_mode=flat",
                    "-rd", f"topcell={TOP}"], capture_output=True, text=True)
    t = rep.read_text()
    cats = collections.Counter(c.strip("'") for c in re.findall(r"<item>.*?<category>(.*?)</category>", t, re.S))
    return {k: v for k, v in cats.items() if not DENSITY.match(k)}


def main():
    gen_device()
    make_tile()
    P, pins = route()
    write(P, pins)
    n_tiles = schematic()
    gate = n_tiles * DEV["w"] * DEV["l"] * DEV["nf"]
    print(f"decap bank: {n_tiles} tiles, {n_tiles * DEV['nf']} fingers, {gate:.0f} um^2 of gate")
    n, ok, tail = lvs()
    report_summary.lvs_result(HERE / "lvs" / f"{TOP}.out", HERE / "lvs" / f"{TOP}_lvs_result.txt", n,
                              "Extracted with 'extract unique': same-name labels count as one net only "
                              "if the metal is connected.")
    print(f"LVS vs {SCH_OUT.name}: {'MATCH' if ok else 'MISMATCH'}  ({n} dummies removed)", *tail, sep="\n  ")
    if "--no-drc" not in sys.argv:
        real = drc()
        report_summary.drc_errors(HERE / "lvs" / f"{TOP}.lyrdb", HERE / "lvs" / f"{TOP}_drc_errors.txt")
        print("KLayout DRC:", "clean" if not real else real)
        n = report_summary.magic_drc(bl.MAGIC, bl.RC, GDS_OUT, TOP, HERE / "lvs" / f"{TOP}_magic_drc.txt")
        print("magic DRC:", "clean" if n == 0 else f"{n} flagged area(s), see lvs/{TOP}_magic_drc.txt")


if __name__ == "__main__":
    main()
