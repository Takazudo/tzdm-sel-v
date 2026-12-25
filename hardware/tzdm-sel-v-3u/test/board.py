#!/usr/bin/env python3
"""Board checks with KiCad: rebuild, design rules, nets, copper isolation and failing mutations.

    /usr/bin/python3 hardware/tzdm-sel-v-3u/test/board.py
"""
from __future__ import annotations

import filecmp
from pathlib import Path
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[3]
VARIANT = 'tzdm-sel-v-3u'
SOURCES = {'layout.py', 'panel.py', 'paper.py', 'build.py', 'fp-lib-table', 'sym-lib-table',
           f'{VARIANT}.kicad_pro', f'{VARIANT}.kicad_sch', *(f'{s}.kicad_sch' for s in ('power', 'channels', 'main', 'lamps'))}


def tree(cad: Path) -> set[str]:
    return {f.relative_to(cad).as_posix() for f in cad.rglob('*') if f.is_file() and f.suffix not in ('.pyc', '.kicad_prl', '.lck')}


def main() -> int:
    committed = REPO / 'hardware' / VARIANT / 'cad'
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(REPO / 'hardware', Path(d) / 'hardware')
        cad = Path(d) / 'hardware' / VARIANT / 'cad'
        for name in tree(cad) - SOURCES:
            (cad / name).unlink()
        sys.path[:0] = [str(cad), str(cad.parent / 'test')]
        import build as B
        import copper
        T, L = B.T, B.L

        B.build()
        B.export()
        if tree(cad) != tree(committed):
            raise SystemExit(f'FAIL generated files differ: {sorted(tree(cad) ^ tree(committed))}')
        _, changed, errors = filecmp.cmpfiles(cad, committed, sorted(tree(cad)), shallow=False)
        if changed or errors:
            raise SystemExit(f'FAIL rebuild differs from the committed files: {changed + errors}')
        print(f'PASS rebuild: {len(tree(cad) - SOURCES)} generated files are identical, with the assembly model and part lists')

        import verify
        nets = T.spec.nets()
        findings = (T.drc(B.PCB) + T.drc(B.PANEL, parity=False) + verify.check_nets(VARIANT, T.pad_nets(B.PCB))
                    + copper.check(B.PCB, nets))
        if findings:
            raise SystemExit('FAIL\n  ' + '\n  '.join(findings))
        print('PASS design rules with schematic parity: 0 violations, 0 unconnected; pad nets pass the circuit rules')
        print(f'PASS copper traced without net names: {len(set(nets.values()) - {None})} separate nets, every open pin alone, ground poured on both sides')

        front, rear = B.LAYERS[L.F], B.LAYERS[L.B]
        pin = lambda ref, name: (L.JACKS[ref][0], L.JACKS[ref][1] + B.G.pads(T.spec.JACK_FP)[name]['at'][1])
        tip, switch = pin('J4', 'T'), pin('J4', 'TN')

        def bridge(net, *points, layer=front):  # drawn on one net, so only its copper tells
            return lambda pcb: T.track(pcb, net, points, layer)

        def cut(net, layer):
            def change(pcb):
                for t in list(pcb.GetTracks()):
                    if t.GetNetname() == net and t.GetClass() == 'PCB_TRACK' and t.GetLayer() == layer:
                        pcb.Delete(t)
            return change

        def no_ground(pcb):
            for z in list(pcb.Zones()):
                pcb.Delete(z)

        def track_of(net):
            return next(n for n in set(nets.values()) if n and T.spec.plain(n) == net)

        first, common = (tuple(a + b for a, b in zip(L.TOGGLES['SW1'][:2], B.G.pads(T.spec.TOGGLE_FP)[n]['at'])) for n in '12')
        faults = {'a bridge from IN 1 to OUT 1': (bridge(track_of('IN1'), pin('J1', 'T'), pin('J4', 'T')), 'IN1'),
                  'a bridge between two contacts of the switch': (bridge(track_of('V1'), first, common), 'COM'),
                  'a cut common contact': (cut(track_of('COM'), rear), 'COM'), 'a cut attenuverter input': (cut(track_of('A2_FB'), rear), 'A2_FB'),
                  'chips without their negative supply': (cut('VEE', rear), 'VEE'), 'missing ground copper': (no_ground, 'ground pour on F.Cu'),
                  'a connected switch pad at OUT 1': (bridge(track_of('OUT1'), switch, (switch[0] + 3, switch[1] + 2), (tip[0] + 3, tip[1] - 2), tip), 'J4.TN')}
        for label, (change, want) in faults.items():
            pcb = B.draw_board()
            change(pcb)
            B.write(pcb)
            seen, rules = [f for f in copper.check(B.PCB, nets) if want in f], T.drc(B.PCB)
            if not seen or not rules:
                raise SystemExit(f'FAIL accepts {label}: copper {seen}, design rules {rules}')
            print(f'PASS rejects {label}: {seen[0]}; design rules report {len(rules)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
