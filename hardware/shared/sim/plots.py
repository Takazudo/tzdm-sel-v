#!/usr/bin/env python3
"""Draw the simulated curves of the architecture pages into doc/public/simulation/ (ngspice 42 and numpy).

    python3 hardware/shared/sim/plots.py [--check]

Every picture names the circuit it was drawn from. --check runs offline and fails when that is no longer the present circuit.
"""
from __future__ import annotations

import math
from pathlib import Path
import sys

import run as S

OUT = S.HERE.parents[2] / 'doc/public/simulation'
INK, MUTED, GRID = '#1f2328', '#59636e', '#d8dee4'
COLOURS = ('#2a78d6', '#c2571a', '#3a8a4d', '#8250b4')
PICTURES = ('centre.svg', 'unchosen.svg', 'step.svg')


def panel(lines, left, top, width, height, title, x_ticks, y_ticks, x_label, y_label, log=True) -> str:
    """One chart on a light surface. lines: {name: (x, y)}; x_ticks: {value: label}; y_ticks: values. Curves are cut at the frame."""
    scale = math.log10 if log else float
    low, high = scale(min(x_ticks)), scale(max(x_ticks))
    px = lambda v: left + (scale(v) - low) / (high - low) * width
    py = lambda v: top + (max(y_ticks) - v) / (max(y_ticks) - min(y_ticks)) * height
    text = lambda a, b, s, more='': f'<text x="{a:.1f}" y="{b:.1f}" {more}>{s}</text>'
    out = [text(left, top - 34, title, f'fill="{INK}" font-weight="600"')]
    for v in y_ticks:
        out += [f'<line x1="{left}" x2="{left + width}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="{GRID if v else MUTED}"/>',
                text(left - 8, py(v) + 4, f'{v:g}', f'fill="{MUTED}" text-anchor="end"')]
    for v, label in x_ticks.items():
        out += [f'<line x1="{px(v):.1f}" x2="{px(v):.1f}" y1="{top}" y2="{top + height}" stroke="{GRID}"/>',
                text(px(v), top + height + 18, label, f'fill="{MUTED}" text-anchor="middle"')]
    out += [text(left + width / 2, top + height + 36, x_label, f'fill="{MUTED}" text-anchor="middle"'), text(left - 8, top - 12, y_label, f'fill="{MUTED}" text-anchor="end"')]
    for n, (name, (x, y)) in enumerate(lines.items()):
        inside = [(a, b) for a, b in zip(x, y) if min(x_ticks) <= a <= max(x_ticks) and min(y_ticks) <= b <= max(y_ticks)]
        points = ' '.join(f'{px(a):.1f},{py(b):.1f}' for a, b in inside)
        out.append(f'<polyline points="{points}" fill="none" stroke="{COLOURS[n]}" stroke-width="2" stroke-linejoin="round"/>')
        if len(lines) > 1:
            at = left + 8 + n * (width - 8) / len(lines)
            out += [f'<line x1="{at:.1f}" x2="{at + 18:.1f}" y1="{top - 16}" y2="{top - 16}" stroke="{COLOURS[n]}" stroke-width="3"/>', text(at + 24, top - 12, name, f'fill="{INK}"')]
    return '\n'.join(out)


def svg(name: str, width: int, height: int, title: str, body: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text('\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" font-family="system-ui, sans-serif" font-size="13">',
        f'<title>{title}</title>', f'<desc>Simulated, not measured. Circuit {S.circuit_digest()}</desc>',
        f'<rect width="{width}" height="{height}" rx="6" fill="#ffffff"/>', *body, '</svg>']) + '\n')


def main() -> int:
    if sys.argv[1:] == ['--check']:
        stale = [n for n in PICTURES if S.circuit_digest() not in (OUT / n).read_text()]
        print(f'FAIL drawn from another circuit: {stale}; run sim/plots.py' if stale else 'PASS: the simulated curves belong to this circuit')
        return bool(stale)
    import numpy as np
    S.LIBRARY[:] = [S.models()]
    hertz = {20: '20 Hz', 100: '100', 1000: '1 k', 10000: '10 k', 20000: ''}
    f = np.geomspace(20, 20e3, 61)
    level = lambda **kw: (f, S.db(S.response('v(main)', f, **kw)[:, 0]))
    first = S._between('in2', 'a2_fb', 'C')
    middle = {'position': 2, 'sources': {'IN 2': 'DC 0 AC 1'}, 'knobs': {'ATTEN 2': 0.5}}
    svg('centre.svg', 640, 380, 'Audio at MAIN with the ATTEN knob in the middle, simulated', [
        panel({'22 pF across the feedback only': level(**middle, tweaks={first: 1e-6}), '22 pF across both resistors': level(**middle)}, 60, 60, 550, 260,
              'Audio left at MAIN with the ATTEN knob in the middle', hertz, (-120, -100, -80, -60, -40, -20, 0), 'Frequency', 'dB')])
    svg('unchosen.svg', 640, 380, 'Channel 1 at MAIN while channel 2 is chosen, simulated', [
        panel({f'{c * 1e12:g} pF': level(position=2, sources={'IN 1': 'DC 0 AC 1'}, contact=c) for c in (1e-12, 2e-12, 4e-12)}, 60, 60, 550, 260,
              'Channel 1 heard at MAIN while channel 2 is chosen', hertz, (-140, -120, -100, -80, -60, -40), 'Frequency', 'dB')])
    lines = {}
    for farad in (0.0, 1e-9, 10e-9):
        t, y = S.tran('v(main)', 1e-7, 210e-6, ideal=True, position=2, sources={'IN 2': 'PULSE(0 1 10u 10n 10n 1 2)'}, cable=farad)
        lines[f'{farad * 1e9:g} nF'] = 1e6 * t[::10], y[::10, 0] - y[0, 0]
    svg('step.svg', 640, 380, 'Step of 1 V at MAIN with three cable capacitances, simulated', [
        panel(lines, 60, 60, 550, 260, 'Step of 1 V at MAIN with this much cable', {0: '0', 50: '50', 100: '100', 150: '150', 200: '200'}, (0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2), 'Microseconds', 'V', log=False)])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
