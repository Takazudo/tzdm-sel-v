#!/usr/bin/env python3
"""Write every generated file from layout.py (KiCad's python + trimesh).

    /usr/bin/python3 hardware/tzdm-sel-v-3u/cad/build.py [--renders DIR]

--renders also writes KiCad pictures to DIR. They are for looking at and are not committed.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
CAD = Path(__file__).resolve().parent
sys.path[:0] = [str(CAD), str(CAD.parents[1] / 'shared/gen'), str(CAD.parents[1] / 'shared/panel')]
import pcbnew  # noqa: E402

import board_tools as T  # noqa: E402
import exports as X  # noqa: E402
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import panel_art as A  # noqa: E402
import paper  # noqa: E402
from panel import PANEL as FACE  # noqa: E402

PCB, PANEL = CAD / f'{L.VARIANT}.kicad_pcb', CAD / f'{L.VARIANT}-panel.kicad_pcb'
LAYERS = {L.F: pcbnew.F_Cu, L.B: pcbnew.B_Cu}


def draw_board():
    board = T.new_board(L.BOARD_T, L.VARIANT, L.REVISION, len(L.LAYERS))
    T.place_parts(board, L.VARIANT, L.positions())
    (x0, x1), (y0, y1) = L.BOARD_X, L.BOARD_Y
    T.outline(board, x0, y0, x1, y1)
    tracks, vias = L.copper()
    for net, layer, width, points in tracks:
        T.track(board, net, points, LAYERS[layer], width)
    for net, x, y in vias:
        T.via(board, net, x, y)
    T.gnd_pour(board, x0 + L.POUR_INSET, y0 + L.POUR_INSET, x1 - L.POUR_INSET, y1 - L.POUR_INSET, layers=LAYERS.values())
    silk(board)
    return board


# Names of the panel parts, each beside or behind its part: (text, x, y, angle)
LABELS = [
    ('IN 1', 6, 76.18, 90),
    ('IN 2', 20.18, 75.4, 0),
    ('IN 3', 34.78, 78.5, 0),
    ('OUT 1', 7.2, 89.85, 90),
    ('OUT 2', 19.85, 89.6, 0),
    ('OUT 3', 33.45, 89.6, 0),
    ('MAIN', 33.33, 113, 0),
    ('OFFSET', 7.05, 113, 0),
    ('SLIDER V1', 6.6, 32.02, 90),
    ('SLIDER V2', 21.02, 30.6, 0),
    ('SLIDER V3', 33.52, 31.6, 0),
    ('ATTEN 1', 7, 60.78, 90),
    ('ATTEN 2', 20.6, 61.18, 90),
    ('ATTEN 3', 33.2, 61.18, 90),
    ('ATTEN OFFSET', 22, 111, 90),
    ('SWITCH', 36.05, 103.8, 0),
    ('tzdm-sel-v-3u r1', 19.4, 57.1, 0),
]
# Test points are existing pads. A short line leads from the name to its pad: (x, y, angle, line start, line end)
TEST_POINTS = {
    'VCC': (15.88, 107.6, 0, (17.66, 108.26), (17.98, 108.43)),
    'VEE': (14.7, 31.9, 0, (14.45, 31.05), (14.45, 30.66)),
    '+5V': (23.68, 36.8, 0, (24.10, 35.94), (24.10, 35.96)),
    '-5V': (20.88, 32.6, 0, (18.95, 32.97), (18.64, 32.97)),
    'GND': (11.08, 25.3, 0, (12.96, 25.95), (13.28, 26.13)),
    'V1': (6.45, 44.3, 0, (7.76, 44.42), (7.77, 44.42)),
    'V2': (27.85, 92.6, 0, (26.55, 93.18), (26.22, 93.28)),
    'V3': (28.75, 89.3, 0, (29.73, 90.15), (29.78, 90.47)),
    'COM': (34.15, 97.7, 0, (32.15, 98.12), (31.79, 98.12)),
}


def silk(board):
    rear = pcbnew.B_SilkS
    for text, x, y, angle in LABELS:
        T.text(board, text, x, y, angle=angle)
    for name, (x, y, angle, start, end) in TEST_POINTS.items():
        T.text(board, name, x, y, angle=angle)
        T.line(board, rear, start, end)
    x, y = 14.8, 10.1
    T.text(board, 'PANEL', x, y + 2.1)
    T.text(board, 'TOP', x, y + 3.6)
    for wing in (-0.7, 0.7):
        T.line(board, rear, (x, y), (x + wing, y + 0.9))
    # At the ends of the header, beside the pads of the jacks above and below it.
    T.text(board, '-12 V', 3.25, 95.2)
    T.text(board, 'RED', 3.25, 106.35)
    T.text(board, 'STRIPE', 3.25, 107.85)
    T.text(board, '+12 V', 16.6, 95.2)


def draw_panel():
    if faults := A.check(FACE):
        raise SystemExit('FAIL panel print: ' + '; '.join(faults))
    panel = T.new_board(L.PANEL_T, f'{L.VARIANT} panel', L.REVISION)
    T.outline(panel, 0, 0, L.PANEL_W, L.PANEL_H)
    for part in FACE.parts:
        if part.window:
            A.window_on(panel, part)
        else:
            T.npth(panel, f'B{part.ref}', part.x, part.y, part.bore, part.ref)
    A.screws_on(panel, FACE)
    A.print_on(panel, FACE)
    return panel


def write(board, path: Path = PCB) -> None:
    T.save(board, path, T.INTERLOCKED_JACKS)


def build() -> None:
    write(draw_board())
    T.panel_project(PANEL.with_suffix('.kicad_pro'))
    T.save(draw_panel(), PANEL, None)


def export() -> None:
    drawings, fab = CAD / 'drawings', CAD / 'fab'
    drawings.mkdir(exist_ok=True)
    fab.mkdir(exist_ok=True)
    X.gerbers(PCB, fab / 'gerber')
    X.gerbers(PANEL, fab / 'panel-gerber')
    X.bom(PCB, fab / f'{L.VARIANT}-bom.csv')
    X.placement(PCB, fab / f'{L.VARIANT}-placement.csv')
    X.check_placement(PCB, fab / f'{L.VARIANT}-bom.csv', fab / f'{L.VARIANT}-placement.csv')
    X.assembly_drawing(PCB, drawings / f'{L.VARIANT}-assembly.svg', L.VARIANT,
                       ['Rear parts are seen from the back. The parts on the front are soldered from the back.'])
    X.layer_svg(PCB, drawings / 'board-front-copper.svg', 'F.Cu,Edge.Cuts')
    X.layer_svg(PCB, drawings / 'board-rear-copper.svg', 'B.Cu,Edge.Cuts', mirror=True)
    (drawings / 'panel-front.svg').write_text(A.svg(FACE))
    (drawings / 'panel-1-to-1.pdf').write_bytes(paper.pdf(FACE))
    G.write_glb(PCB, A.meshes(FACE, L.BOARD_T + G.FRONT_Z), CAD / f'assembly/{L.VARIANT}-assembly.glb', X.parts(PCB), L.BOARD_T, L.PANEL_T,
                nuts=A.nut_colours(FACE))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--renders', type=Path)
    a = ap.parse_args()
    build()
    export()
    if a.renders:
        a.renders.mkdir(parents=True, exist_ok=True)
        for pcb, name in ((PCB, 'board'), (PANEL, 'panel')):
            for side, view in (('top', 'front'), ('bottom', 'rear')):
                X.render(pcb, a.renders / f'{name}-{view}.png', side, 700, 1800)


if __name__ == '__main__':
    main()
