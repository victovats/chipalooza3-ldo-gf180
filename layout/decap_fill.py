"""MOS decoupling capacitor in the free space of the block (VIN to VSS).

Used by route_v2.py after a first write of the layout:
    decap_fill.add(P, gds, cell, um)

Free space = the block outline minus everything on the device layers and metal1 /
metal2 (grown by CLEAR); wiring on metal3-5 may pass over the decap. The decap is one
gLayout nfet_06v0 (DEV: gate = VIN, source / drain / bulk = VSS), mirrored top-to-bottom
so its gate bar is on top and its source / drain / bulk bars at the bottom, centred in
the largest free rectangle that holds it. Connections:
  VIN  a via2 wherever VIN metal3 crosses the gate bar (the VIN riser beside RrefEA)
  VSS  via stacks (metal2 -> metal5) from the bottom bars into the VSS metal5 rail above
       them, at columns where no other net's metal3 / metal4 is within spacing
"""
import json
import subprocess
import sys

import numpy as np
import klayout.db as db

import build_layout as bl
import redundant_vias as rv

DEV = {"type": "nmos", "w": 38, "l": 9, "nf": 4, "v5": False}
CELL = bl.gl_cell(DEV)                       # gl_nmos_38x9_4
CLEAR = 1.5                                  # um, from every device-layer / metal1 / metal2 shape
UPPER = {42, 46, 81, 40, 41, 75}             # metal3-5, via3/4, MIM top plate: may pass over
GRID = 0.25


def ensure_cell():
    terms = json.loads((bl.GL / "terms.json").read_text())
    if CELL in terms and (bl.MAG / f"{CELL}.mag").exists():
        return terms[CELL]
    (bl.GL / "_spec_decap.json").write_text(json.dumps({CELL: DEV}))
    p = subprocess.run([bl.GLPY, str(bl.HERE / "gl_devices.py"), str(bl.GL / "_spec_decap.json"), str(bl.GL)],
                       capture_output=True, text=True)
    (bl.GL / "_spec_decap.json").unlink()
    if f"GL {CELL}" not in p.stdout:
        sys.exit(f"gLayout failed for the decap\n{p.stdout[-1500:]}{p.stderr[-3000:]}")
    (bl.MAG / "_gds.tcl").write_text(f"gds read ../gl/{CELL}.gds\nwriteall force\nquit -noprompt\n")
    bl.run_magic("_gds.tcl", bl.MAG)
    (bl.MAG / "_gds.tcl").unlink()
    return json.loads((bl.GL / "terms.json").read_text())[CELL]


def _max_rect(g, wmin, hmin):
    """Largest all-True rectangle in grid g (rows = y) with width >= wmin and height >= hmin cells."""
    H, W = g.shape
    h = np.zeros(W, int)
    best = (0, None)
    for j in range(H):
        h = np.where(g[j], h + 1, 0)
        st = []
        for i in range(W + 1):
            cur = h[i] if i < W else 0
            s = i
            while st and st[-1][1] >= cur:
                s, hh = st.pop()
                if hh >= hmin and (i - s) >= wmin and hh * (i - s) > best[0]:
                    best = (hh * (i - s), (s, j - hh + 1, i, j + 1))
            st.append((s, cur))
    return best[1]


def add(P, gds, cell, um):
    terms = ensure_cell()
    rects, _ = bl.parse_mag(bl.MAG / f"{CELL}.mag")
    cb = bl.bbox([r for v in rects.values() for r in v])            # cell bbox, internal units
    tw, th = (cb[2] - cb[0]) / um(1), (cb[3] - cb[1]) / um(1)

    ly, top, l2n, m, v = rv._connectivity(gds, cell)
    d = ly.dbu
    occ = db.Region()
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        if info.datatype == 10 or info.layer == 0 or info.layer in UPPER:
            continue
        occ += db.Region(top.begin_shapes_rec(li))
    bb = top.dbbox()
    free = db.Region(top.bbox()).sized(-round(1.0 / d)) - occ.merged().sized(round(CLEAR / d))
    xs, ys = np.arange(bb.left, bb.right, GRID), np.arange(bb.bottom, bb.top, GRID)
    g = np.zeros((len(ys), len(xs)), bool)
    for p in free.each():
        for tp in db.Region(p).decompose_trapezoids_to_region().each():
            q = tp.bbox().to_dtype(d)
            # round outward: adjacent pieces must not leave an empty grid row between them
            # (over-fills by < GRID, well inside the CLEAR margin)
            g[int(np.floor((q.bottom - bb.bottom) / GRID)):int(np.ceil((q.top - bb.bottom) / GRID)),
              int(np.floor((q.left - bb.left) / GRID)):int(np.ceil((q.right - bb.left) / GRID))] = True
    r = _max_rect(g, int(np.ceil(tw / GRID)), int(np.ceil(th / GRID)))
    if r is None:
        sys.exit("decap: no free rectangle large enough")
    x0, y0 = bb.left + r[0] * GRID, bb.bottom + r[1] * GRID
    x1, y1 = bb.left + r[2] * GRID, bb.bottom + r[3] * GRID
    cx, cy = round((x0 + x1) / 2 / 0.005) * 0.005, round((y0 + y1) / 2 / 0.005) * 0.005

    # instance, mirrored top-to-bottom (cell y -> cy - y)
    P.extra_uses = getattr(P, "extra_uses", []) + [
        f"use {CELL}  CDEC", "timestamp 0", f"transform 1 0 {um(cx)} 0 -1 {um(cy)}",
        f"box {cb[0]} {cb[1]} {cb[2]} {cb[3]}"]
    bar = {k: (cx + v_[0], cx + v_[1], cy - v_[2]) for k, v_ in terms.items()}   # x0, x1, y (0.5 um tall)

    # VIN: via2 wherever VIN metal3 crosses the gate bar
    gx0, gx1, gy = bar["G"]
    vin = next(n for n in l2n.netlist().circuit_by_name(cell).each_net() if n.name == "VIN")
    vin_m3 = l2n.shapes_of_net(vin, m[3], True).merged()
    gate = db.Region(db.DBox(gx0, gy - 0.25, gx1, gy + 0.25).to_itype(d))
    hits = (vin_m3 & gate).merged()
    n_vin = 0
    for h in hits.each():
        b = h.bbox().to_dtype(d)
        if b.width() >= 0.5:
            P.rect("via2", b.left + 0.1, gy - 0.15, b.right - 0.1, gy + 0.15)
            n_vin += 1
    if not n_vin:
        sys.exit("decap: no VIN metal3 crosses the gate bar")

    # VSS: via stacks from the bottom bars (S, D, bulk) into the VSS metal5 rail
    vss = next(n for n in l2n.netlist().circuit_by_name(cell).each_net() if n.name == "VSS")
    same = {k: l2n.shapes_of_net(vss, m[k], True) for k in (3, 4, 5)}
    allm = {k: db.Region(top.begin_shapes_rec(ly.find_layer(*rv.MET[k]))).merged() for k in (3, 4)}
    # bottom after the flip: source, drain and the bulk ring's other bar (mirror of the listed one)
    ys_bars = [cy - terms["S"][2], cy - terms["D"][2], cy - abs(terms["B"][2])]
    ylo, yhi = min(ys_bars) - 0.25, max(ys_bars) + 0.25
    rail = same[5].merged()
    n_vss, x = 0, gx0 + 1.0
    while x <= gx1 - 1.0:
        col = db.Region(db.DBox(x - 0.5, ylo - 0.9, x + 0.5, yhi + 0.1).to_itype(d))
        ok = (col & rail).area() == col.area()
        for k in (3, 4):
            halo = col.sized(round(rv.SPACE[k] / d))
            if not (halo & (allm[k] - same[k])).is_empty():
                ok = False
        if ok:
            P.rect("metal3", x - 0.5, ylo - 0.9, x + 0.5, yhi + 0.1)
            for yb in ys_bars:
                P.rect("via2", x - 0.4, yb - 0.15, x + 0.4, yb + 0.15)
            P.wvia(3, 5, x, ylo - 0.45, w=0.8)
            n_vss += 1
            x += 4.0
        else:
            x += 0.5
    if n_vss < 2:
        sys.exit(f"decap: only {n_vss} VSS via stacks fit")
    gate_area = DEV["w"] * DEV["l"] * DEV["nf"]
    return dict(center=(cx, cy), region=(x0, y0, x1, y1), vin_vias=n_vin, vss_stacks=n_vss, gate_um2=gate_area)
