#!/usr/bin/env python3
"""Channel separation, phase margins and the knob in the middle with the stray capacitance of the finished board (KiCad's python + numpy, ngspice 42).

    /usr/bin/python3 hardware/tzdm-sel-v-3u/test/stray.py [--check]

Without --check it reads the copper, runs three gates of shared/sim/run.py again and writes stray.json. --check needs no
simulator: it confirms that the record belongs to the present copper and circuit.

The estimates lean to the high side. To ground: 0.1 pF per mm of track (a 0.25 mm track with ground 0.2 mm away on both
sides and on the other face has about 0.08) and 0.5 pF for every pad and via, on top of the capacitance in the chip models.
Between nets: 0.04 pF per mm of track or pad beside a 0.25 mm gap, less in proportion to a wider gap, without the shielding
of the ground copper in between; 0.02 pF where tracks cross on opposite faces. The 1 pF of an open contact comes on top.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'shared/gen'), str(HERE.parents[1] / 'shared/sim')]
import fit as F  # noqa: E402
import run as S  # noqa: E402
import spec  # noqa: E402

RECORD = HERE / 'stray.json'
TRACK, PAD = 0.1, 0.5               # pF per mm, pF per pad or via
BESIDE, GAP, CROSSING, REACH = 0.04, 0.25, 0.02, 3.0  # pF per mm at this gap in mm; pF; mm
STEP = 0.25                         # mm of track per step of the estimate
SMALLEST = 0.005                    # pF; smaller couplings are left out
CONTACT_MAX = 3.0                   # pF from COM to the net of an open contact, with the contact itself: the brief's room for -60 dB
LIMIT = 45.0                        # degrees
NODES = tuple(F.SENSITIVE)
SUPPLIES = {spec.GND, 'VCC', 'VEE', spec.P5V, spec.N5V}
SIGNALS = tuple(sorted({spec.plain(n) for n in S.NETS.values() if n} - SUPPLIES))


def ground() -> dict[str, float]:
    """{net without its sheet: pF to ground} of every signal net."""
    import pcbnew
    board = pcbnew.LoadBoard(str(F.CAD / f'{F.L.VARIANT}.kicad_pcb'))
    out: dict[str, float] = {}
    items = [(t.GetNetname(), PAD if t.GetClass() == 'PCB_VIA' else TRACK * t.GetLength() / 1e6) for t in board.GetTracks()]
    items += [(p.GetNetname(), PAD) for f in board.GetFootprints() for p in f.Pads()]
    for net, farad in items:
        if spec.plain(net) in SIGNALS:
            out[spec.plain(net)] = out.get(spec.plain(net), 0.0) + farad
    return {n: round(v, 2) for n, v in sorted(out.items())}


def coupling(d: dict) -> dict[str, dict[str, float]]:
    """{sensitive net: {other signal net: pF}} from tracks and pads."""
    pads: dict[str, list] = {}
    for p in d['parts'].values():
        sides = (F.L.F, F.L.B) if p['footprint'] in spec.THROUGH_FP else (F.L.B,)
        for name, net in p['nets'].items():
            pads.setdefault(spec.plain(net), []).append((F.pad(p, name), sides))
    return {node: {net: c for net in SIGNALS if net != node and (c := _between(d['tracks'], pads, node, net)) >= SMALLEST} for node in NODES}


def _between(tracks: dict, pads: dict, node: str, net: str) -> float:
    near = lambda shape, side: min([F.G.clearance(shape, other) for other, sides in pads.get(net, ()) if side in sides]
                                   + [F.G.clearance(shape, dot) for *_, dot in dots.get((net, side), ())], default=math.inf)
    share = lambda gap: BESIDE * GAP / max(gap, GAP) if gap < REACH else 0.0
    dots = {}
    for n in (node, net):
        for a, b, width, side in tracks.get(n, ()):
            count = max(1, math.ceil(math.dist(a, b) / STEP))
            dots.setdefault((n, side), []).extend((math.dist(a, b) / count, ('circle', a[0] + (b[0] - a[0]) * (k + 0.5) / count, a[1] + (b[1] - a[1]) * (k + 0.5) / count, width)) for k in range(count))
    farad = sum(long * share(near(dot, side)) for side in F.L.LAYERS for long, dot in dots.get((node, side), ()))
    for shape, sides in pads.get(node, ()):
        long = shape[3] if shape[0] == 'circle' else max(shape[3] - shape[1], shape[4] - shape[2])
        farad += sum(long * share(near(shape, side)) for side in sides)
    farad += CROSSING * sum(F._segment_gap(s, t) < 0 for s in tracks.get(node, ()) for t in tracks.get(net, ()) if s[3] != t[3])
    return round(farad, 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    found, into = ground(), coupling(F.read())
    if a.check:
        record = json.loads(RECORD.read_text())
        if record['circuit_sha256'] != S.circuit_digest() or record['stray_pF'] != found or record['coupling_pF'] != into:
            print('FAIL stray.json belongs to another circuit or other tracks; run test/stray.py')
            return 1
    else:
        load = {(n.lower(), '0'): pf * 1e-12 for n, pf in found.items()}
        for node, nets in into.items():
            for net, pf in nets.items():
                if (net.lower(), node.lower()) not in load:
                    load[node.lower(), net.lower()] = pf * 1e-12
        S.LIBRARY[:] = [S.models()]
        with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            run = lambda f, items: list(pool.map(f, items))
            channels, middle, loops = S.unchosen(run, load)[1], S.centre_leak(run, load)[1], S.loops(run, load)[1]
        record = dict(circuit_sha256=S.circuit_digest(), stray_pF=found, coupling_pF=into, unchosen_dB={k[len('position '):].replace(', at 1 kHz and 10 kHz, dB', ''): v for k, v in channels.items() if k.startswith('position') and 'channel' in k},
                      middle_dB=middle['at 1 kHz and 10 kHz, dB'], phase_margin=loops['phase margin, degrees'])
        RECORD.write_text(json.dumps(record, indent=1) + '\n')
    channels, margins, middle = record['unchosen_dB'], record['phase_margin'], record['middle_dB']
    loud, low = max(channels, key=lambda k: channels[k][1]), min(margins, key=margins.get)
    contact = max(into['COM'].get(n, 0.0) for n in ('V1', 'V3')) + S.CONTACT * 1e12
    ok = True
    for good, text in ((channels[loud][1] <= -60, f'a channel that is not chosen is at {channels[loud][1]:.1f} dB or less at 10 kHz (position {loud}), limit -60'),
                       (contact <= CONTACT_MAX, f'{contact:.2f} pF at most across an open contact with its tracks and pads, limit {CONTACT_MAX:g}'),
                       (margins[low] >= LIMIT, f'phase margin {margins[low]:.1f} degrees at the worst amplifier ({low}), limit {LIMIT:g}')):
        ok &= good
        print(f'{"PASS" if good else "FAIL"} with the stray capacitance of the tracks: {text}')
    print(f'REPORT audio with a knob exactly in the middle, equal capacitors: {middle["equal capacitors"][0]:.1f} dB at 1 kHz and {middle["equal capacitors"][1]:.1f} dB at 10 kHz')
    return not ok


if __name__ == '__main__':
    raise SystemExit(main())
