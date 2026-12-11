# LDO Layout

Layout of the GF180MCU capless LDO (5 V → 3.3 V, 10 mA) and its Chipalooza slot 18.
Results and specs are in the [project README](../README.md); schematic simulations in the
[simulation README](../simulations/README.md).

| | |
|---|---|
| Block `ldo_v2.gds` | 191.8 × 121.4 µm, incl. test buffers |
| Slot `../gds/slot_18.gds` | 1274.27 × 412.71 µm, top cell `slot_18` |
| DRC (official KLayout deck, 770 rules) | [block clean](lvs/ldo_v2_drc_errors.txt), [slot clean](lvs/slot_18_drc_errors.txt) (only whole-die density entries, met by chip fill) |
| DRC (magic, as in the shuttle precheck) | [block clean](lvs/ldo_v2_magic_drc.txt), [slot clean](lvs/slot_18_magic_drc.txt) |
| LVS (netgen vs the schematic) | [block match](lvs/ldo_v2_lvs_result.txt), [slot match](lvs/slot_18_lvs_result.txt), no property errors |
| Harness integration | slot placed in the latest harness; no full-chip DRC errors in or at slot 18 |

All block views are mirrored top-to-bottom, the way the block sits in the slot. Colours:
green = diffusion, red = poly, blue = metal1, amber = metal2, teal = metal3, purple = metal4,
orange = metal5, grey = MIM top plate; small dark squares are contacts and vias.

## 1. The block

![block, labelled](doc/v2_labelled.png)

| Part | What it is |
|---|---|
| NMOS group | input pair MIN1/MIN2, tail mirror MREF/MTAIL, MPDREF, level-shifter NMOS, MENDISCHARGE — one p+ ring |
| PMOS group | mirror load MLOAD1/2, cascodes MCASC1/2, MENPASSOFF, level-shifter PMOS, MBIASSW — one n-well |
| MPASS | pass transistor, 630 µm / 0.55 µm, 3 rows × 70 fingers |
| Cc | 3 pF MIM Miller cap, 27.35 × 54.5 µm |
| Rref, R1 / R2 | bias resistor; feedback divider of 13 interleaved unit resistors (D A A B A B A B A B A A D) |
| MCDEC | 2.9 pF MOS decap, VIN to VSS, in the largest free space ([decap_fill.py](decap_fill.py)) |
| Test buffers | RrefEA (2 MΩ), bias mirror, MPDEA, followers MFBBUF / MEAOUTBUF |

## 2. Devices and matching

Transistor groups are built by [core_groups.py](core_groups.py) with gLayout:

* **2-D common centroid**: the input pair and mirror load are folded into two rows,
  A B B A over B A A B, so both devices share one centroid; two dummies at every row end.
* **Shared diffusion, rings and tap rows**: one ring per group instead of one per device.
* **Resistors**: R1 / R2 interleaved with dummies at both ends, so their ratio (which sets
  VOUT) tracks.
* Each group passes DRC and LVS on its own ([check_groups.py](check_groups.py)).

![input pair, 2-D common centroid](doc/v2_input_pair.png)

## 3. Wiring

[route_v2.py](route_v2.py), on top of the placement ([place_v2.py](place_v2.py)):

* **Power**: VIN and VSS rails are 6 µm metal5 edge to edge; the VOUT bus runs to the VOUT
  side. The pass device is strapped with alternating VIN / VOUT metal4 straps.
* **Kelvin sense**: R1/R2 senses VOUT at the pin, not next to the divider, so the bus
  resistance is inside the loop (load regulation 0.36 → 0.27 %).
* **Cc**: other metal4 keeps 1.2 µm from its bottom plate (MIMTM rules).
* **Redundant vias**: every single-cut routing via gets a second cut where spacing allows
  ([redundant_vias.py](redundant_vias.py)).

Power grid (metal5, metal4) and signal routing (metal3, metal4):

![power grid](doc/v2_power_grid.png)

![signal routing](doc/v2_signal_routing.png)

## 4. Slot 18

[slot18.py](slot18.py) places the block (mirrored left-right) at the left of the slot and
wires it to the harness pins ([harness_slot_pins.json](harness_slot_pins.json)):

| LDO pin | Slot pin |
|---|---|
| VIN / VSS | `vdd_5v0` / `vss_5v0` (right edge, metal5) |
| EN / VREF | `enable` / `vbias` (right edge) |
| VOUT / FB_BUF | `s18_an[1]` / `s18_an[0]` (dedicated pads, left edge) |
| EAOUT_BUF | `analog_bus0` (shared analog line) |

The signals cross the slot in a channel with a VSS guard track between each pair and a VSS
metal4 plane above them. VIN and VSS are kept apart, not stacked. The slot outline equals
the harness's `slot18_wrapper` box.

![slot 18](doc/slot18_overview.png)

**Unused digital outputs.** `dig_out[0..11]` are not used. Left floating they could sit
mid-rail and draw current in the harness multiplexer, which would spoil a 3.3 V supply
current measurement, so each is tied to `vss_3v3` right at the pins through its own metal3
resistor (`rm3`, 5 µm, about 1.6 Ω). The resistor keeps the pins separate nets for LVS.

![dig_out tie-off](doc/slot18_dig_out_tie.png)

**Chip art** ([chip_art.py](chip_art.py)): a halftone of the designer's dog
([cut-out](art/dog_cutout.png)) and "VN" on metal5, floating, in the free space above the
channel. Metal5 looks bright under a microscope, so bigger squares are lighter fur. Fill
is blocked on metal3–5 over the art so it stays visible.

![chip art](doc/chip_art_preview.png)

## 5. Extraction and EM / IR

[pex/pex.tcl](pex/pex.tcl) writes C-only and full RC netlists, simulated with the same
testbenches as the schematic (results in the [project README](../README.md#7-simulation-results)).

[pex/emir_check.py](pex/emir_check.py), 10 mA load, design-manual limits (DC, 110 °C):

| Element | Current density | Limit |
|---|---|---|
| VIN / VOUT metal5 bus (6 µm) | 1.68 mA/µm | 2.2 |
| Pass-device metal4 strap | 0.39 mA/µm | 1.0 |
| via2 / via3 under each strap | 0.058 mA per via | 0.28 |

IR drop, pin to farthest point: VIN 10.5 mV, VOUT 4.6 mV, VSS 0.8 mV.

## 6. Reproduce

```sh
cd layout
glpy core_groups.py gl            # device groups (gLayout environment)
python3 check_groups.py           # group DRC + LVS
python3 place_v2.py snug          # placement
python3 route_v2.py               # wiring, decap, redundant vias, DRC, LVS -> ldo_v2.gds
python3 slot18.py                 # slot 18 -> ../gds/slot_18.gds, DRC, LVS
cd pex && magic -dnull -noconsole -rcfile $PDK_ROOT/gf180mcuD/libs.tech/magic/gf180mcuD.magicrc pex.tcl
python3 emir_check.py             # EM / IR
cd ../../simulations
python3 run_sims.py --pex rc --corners
python3 stability.py --pex rc
cd ../layout && python3 make_doc_images.py   # the pictures in this README
```
