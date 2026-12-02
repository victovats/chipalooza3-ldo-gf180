"""Redundant vias: give every single-cut routing via a second cut where it fits.

Used by route_v2.py after a first write of the layout:
    n = redundant_vias.add(P, gds, cell)

For each via in the painted routing (P, the Painter) that magic turns into a
single cut, the via area is lengthened by one cut pitch (0.54 um) in the first
of the four directions where the grown metal pads (via area + 0.06 um on every
side, 0.09 um on metal5, on both metals) keep the metal spacing to every other net, and the new via
area keeps 0.36 um from any other via on the same layer. Nets come from a
connectivity extraction of the first GDS (the change adds no connections).
A via area of 0.82 um or more in one direction always gives two cuts
(magic's squares-grid: 0.26 um cuts, 0.26 um space, 0.01 um border).
"""
import klayout.db as db

CUT, PITCH = 0.26, 0.54
ENC = {1: 0.06, 2: 0.06, 3: 0.06, 4: 0.06, 5: 0.09}     # pad margin (metal5: 0.44 um minimum width, MT.1)
SPACE = {1: 0.23, 2: 0.28, 3: 0.28, 4: 0.28, 5: 0.46}       # metal spacing (um)
VIA_SPACE = 0.36
MET = {1: (34, 0), 2: (36, 0), 3: (42, 0), 4: (46, 0), 5: (81, 0)}
VIA = {1: (35, 0), 2: (38, 0), 3: (40, 0), 4: (41, 0)}


def _connectivity(gds, cell):
    ly = db.Layout()
    ly.read(str(gds))
    top = ly.cell(cell)
    l2n = db.LayoutToNetlist(db.RecursiveShapeIterator(ly, top, []))

    def mk(a, b=0):
        li = ly.find_layer(a, b)
        return l2n.make_layer(li, f"l{a}_{b}") if li is not None else l2n.make_layer(f"e{a}_{b}")
    comp, poly, cont = mk(22), mk(30), mk(33)
    m = {k: mk(*v) for k, v in MET.items()}
    v = {k: mk(*x) for k, x in VIA.items()}
    fuse, resmk = mk(75), mk(110, 5)
    sd, pc = comp - poly, poly - resmk
    v4c, v4m = v[4] & fuse, v[4] - fuse
    for n, r in (("sd", sd), ("pc", pc), ("v4c", v4c), ("v4m", v4m)):
        l2n.register(r, n)
    for r in (sd, pc, fuse, *m.values(), v[1], v[2], v[3], v4c, v4m, cont):
        l2n.connect(r)
    l2n.connect(cont, sd), l2n.connect(cont, pc), l2n.connect(cont, m[1])
    for k in (1, 2, 3):
        l2n.connect(v[k], m[k]), l2n.connect(v[k], m[k + 1])
    l2n.connect(v4m, m[4]), l2n.connect(v4m, m[5]), l2n.connect(v4c, fuse), l2n.connect(v4c, m[5])
    l2n.extract_netlist()
    return ly, top, l2n, m, {1: v[1], 2: v[2], 3: v[3], 4: v4m}


def add(P, gds, cell, um):
    """P: route_v2 Painter (paint in magic internal units); um: microns -> internal units."""
    ly, top, l2n, m, v = _connectivity(gds, cell)
    dbu = ly.dbu
    R = lambda x0, y0, x1, y1: db.Region(db.Box(int(round(x0 / dbu)), int(round(y0 / dbu)),
                                                int(round(x1 / dbu)), int(round(y1 / dbu))))
    allm = {k: db.Region(top.begin_shapes_rec(ly.find_layer(*MET[k]))).merged() for k in MET}
    cuts = {k: db.Region(top.begin_shapes_rec(ly.find_layer(*VIA[k]))) for k in VIA}
    added = {k: [] for k in MET}            # (net id, pad region) accepted so far, per metal layer
    added_v = {k: db.Region() for k in VIA}
    # MIM cap bottom plate (metal4 under the cap): magic's MIMTM.1 wants other metal4 1.2 um away;
    # vias already closer than that are left as they are
    fuse = ly.find_layer(75, 0)
    plate = allm[4].interacting(db.Region(top.begin_shapes_rec(fuse))) if fuse is not None else db.Region()
    n_single = n_done = 0
    for k in (1, 2, 3, 4):
        rects = P.L.paint.get(f"via{k}", [])
        for idx, (a, b, c, d) in enumerate(list(rects)):
            x0, y0, x1, y1 = a / um(1), b / um(1), c / um(1), d / um(1)
            area = R(x0, y0, x1, y1)
            mine = cuts[k].interacting(area)
            if mine.count() != 1:
                continue
            n_single += 1
            cb = mine.bbox()
            pt = db.DPoint(cb.center().x * dbu, cb.center().y * dbu)
            net = l2n.probe_net(v[k], pt)
            if net is None:
                continue
            same = {j: l2n.shapes_of_net(net, m[j], True) for j in (k, k + 1)}
            for dx, dy in ((PITCH, 0), (-PITCH, 0), (0, PITCH), (0, -PITCH)):
                nx0, ny0 = min(x0, x0 + dx), min(y0, y0 + dy)
                nx1, ny1 = max(x1, x1 + dx), max(y1, y1 + dy)
                new = R(nx0, ny0, nx1, ny1)
                pads = {j: R(nx0 - ENC[j], ny0 - ENC[j], nx1 + ENC[j], ny1 + ENC[j]) for j in (k, k + 1)}
                ok = True
                for j in (k, k + 1):
                    pad = pads[j]
                    if j == 4 and not (pad.sized(int(round(1.25 / dbu))) & (plate - same[4])).is_empty():
                        ok = False
                        break
                    others = allm[j] - same[j]
                    halo = pad.sized(int(round(SPACE[j] / dbu)))
                    if not (halo & others).is_empty():
                        ok = False
                        break
                    for nid, r in added[j]:
                        if nid != net.cluster_id and not (halo & r).is_empty():
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    continue
                vh = new.sized(int(round(VIA_SPACE / dbu)))
                if not ((vh & (cuts[k] - mine)).is_empty() and (vh & added_v[k]).is_empty()):
                    continue
                rects[idx] = (um(nx0), um(ny0), um(nx1), um(ny1))
                for j in (k, k + 1):
                    P.rect(f"metal{j}", nx0 - ENC[j], ny0 - ENC[j], nx1 + ENC[j], ny1 + ENC[j])
                    added[j].append((net.cluster_id, pads[j]))
                added_v[k] += new
                n_done += 1
                break
    return n_single, n_done
