"""Names and signal path printed on the panel. The positions come from layout.py; panel_art.py draws the rest."""
from __future__ import annotations

import layout as L
import panel_art as A

NAMES = {**{f'J{n}': f'IN {n}' for n in (1, 2, 3)}, **{f'J{n + 3}': f'OUT {n}' for n in (1, 2, 3)}, 'J7': 'MAIN', 'J8': 'OFFSET',
         **{f'RV{n}': f'V{n}' for n in (1, 2, 3)}, **{f'RV{n}': 'ATTEN' for n in (4, 5, 6, 7)}}
FEED = L.SWITCH_Y                           # the line that takes OUT 1 and OUT 2 to the switch


def _control(ref, x, y):
    if ref in L.TOGGLES:                    # the lever points at the number of the channel that MAIN takes
        return A.Part(ref, 'toggle', x, y, bore=L.TOGGLE_BORE_D, sideways=('1', '2', '3'))
    if L.spec.POTS[ref][1] == 'slider':
        return A.Part(ref, 'window', x, y, NAMES[ref], window=(*L.SLIDER_SLOT, L.SLIDER_SLOT[0] / 2), dy=L.SLIDER_SLOT[1] / 2 + 2.1, size=2.3)
    return A.Part(ref, 'trimmer', x, y, NAMES[ref], L.POT_BORE_D, bipolar=True, size=1.9)


PANEL = A.Panel(
    'sel-v', L.PANEL_W, L.PANEL_H,
    [A.Part(r, 'out' if r in L.spec.OUTPUTS else 'in', x, y, NAMES[r], L.JACK_BORE_D, size=2.0) for r, (x, y, _) in L.JACKS.items()]
    + [_control(r, x, y) for r, (x, y, _) in (L.POTS | L.TOGGLES).items()],
    [[f'RV{n}', f'RV{n + 3}', f'J{n}', f'J{n + 3}'] for n in (1, 2, 3)]
    + [['J4', (L.LEFT, FEED), 'SW1'], ['J5', (L.CENTRE, FEED)], ['J6', 'SW1'], ['SW1', 'J7'], ['J8', 'RV7', 'J7']])
