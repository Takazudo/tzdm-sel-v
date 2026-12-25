# tzdm-sel-v-3u

Three voltages from sliders with an attenuverter and an IN each, a switch that sends one of them to MAIN, and OFFSET, for Eurorack 3U, 8HP. J1 to J3 are IN 1 to IN 3, J4 to J6 OUT 1 to OUT 3, J7 is MAIN and J8 OFFSET. RV1 to RV3 are the sliders with a lamp in the lever, RV4 to RV6 their attenuverters with a click in the middle, RV7 is the attenuverter of OFFSET. SW1 is the switch. The power header is shrouded. Digital work on physical hold.

- `cad/layout.py` is the only source of the board and panel geometry, including every track and via. After a change, run `/usr/bin/python3 cad/build.py` (KiCad 10.0.9, trimesh) and `/usr/bin/python3 test/stray.py` (ngspice 42), then commit every file they write. `cad/build.py --renders DIR` also writes pictures to look at.
- `cad/panel.py` holds the names on the panel and the signal path of its lines. Positions come from `layout.py`, the look from `hardware/shared/panel/`.
- `cad/paper.py` draws `cad/drawings/panel-1-to-1.pdf`: the panel at its real size on A4, with plugs and the lever of the switch.
- The schematics and `cad/tzdm-sel-v-3u.kicad_pro` come from `hardware/shared/gen/`.
- `cad/fab/` holds Gerbers, drill files, the parts list and the placement file for review only. `cad/assembly/` holds the 3D model.
- `test/check.sh` (needs KiCad) covers the rebuild, design rules, nets and copper isolation, and checks that the record of the simulation with tracks belongs to the present tracks. `test/offline.sh` (Python standard library) covers the mechanical fit and the placement limits. Both include failing mutations. `python3 test/fit.py --report` prints every value.

## Rules for the layout

- `COM` is the common contact of the switch, R401 and an input of U4. U4 and R401 stand beside the switch so that it stays short. Its tracks keep away from V 1 and V 3: a capacitance of 4 pF across an open contact would let -59 dB of the other channel through.
- `SENSITIVE` in `test/fit.py` lists the quiet nets, their longest length and the nets that may run beside them.
- The sliders stand 0.7 mm above the small pots and the pots' terminals 0.3 mm above the sleeve pads of the jacks. Do not move one row alone.
- The slider terminals, jacks, pots, switch and header are soldered from the rear: leave room at their pins.
- The parts were placed and the tracks routed by programs that are not kept. The committed coordinates are the reference; move single parts and tracks by hand and let the checks judge the result.

See [shared hardware](../shared/README.md) for the board tools.
