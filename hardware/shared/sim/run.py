#!/usr/bin/env python3
"""Simulate the channels, the switch and MAIN, and write results.json.

    python3 hardware/shared/sim/run.py            # fetch the model if needed, run every gate, write results.json
    python3 hardware/shared/sim/run.py --check    # offline: the recorded results belong to the current circuit

Decks are built from gen/spec.py. TI does not allow its models to be redistributed: they stay in the git-ignored cache and only
the URL and hash are recorded here. Needs ngspice 42 and numpy.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / 'gen')]
import spec  # noqa: E402

if '--check' not in sys.argv:  # the offline check runs in CI without numpy
    import numpy as np

RESULTS = HERE / 'results.json'
CACHE = ROOT / '.circuit-cache/models'
OPAMP = {'part': 'OPA4197IDR and OPA2197IDR (the model covers OPAx197)', 'title': 'TI OPAx197 PSpice Model (Rev. D), Final 1.3',
         'url': 'https://www.ti.com/lit/zip/SBOMA34',
         'sha256': '9e55fcaa23d54cee025dda3fa9872b11c41c531f82e0802c2b93d51e943666e5',
         'file': 'OPAx197.LIB', 'file_sha256': 'fc5b020e63346e511bd808bf41c856b0150b000bcf8a41fe00eeececb1f422a5'}
# The op amp model's noise generators have zero DC, AC and transient output but stall ngspice's operating point search.
NOISE = re.compile(r'(?s)\.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0\.1 GLF=0\.1352 RNV=35\.8\n.*?\.ENDS  VNSE_OPAx197')
NOISELESS = '.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0.1 GLF=0.1352 RNV=35.8\nVNOISELESS 1 2 0\n.ENDS  VNSE_OPAx197'

# OPA4197 data sheet: 10 MHz, 120 dB, 20 V/us, output to 0.2 V from the rails, 65 mA, 1.6 pF differential and 6.4 pF common-mode input capacitance.
MODELS = '''.subckt SIMPLE p n vp vm o
CD p n 1.6p
CP p 0 6.4p
CN n 0 6.4p
G1 0 x value={limit(1e-3*(v(p)-v(n))*62.83, 1.99e-2, -1.99e-2)}
R1 x 0 15.9Meg
C1 x 0 1n
D1 x hi DCL
D2 lo x DCL
BH hi 0 V=max(v(vp)-0.9, 0.5*(v(vp)+v(vm)))
BL lo 0 V=min(v(vm)+0.9, 0.5*(v(vp)+v(vm)))
.model DCL D (IS=1e-14 N=1)
B2 y 0 V=v(x)
R2 y o 50
.ends'''
FUSE_R = 4.5                       # 1206L016 R1max, one hour after reflow or a trip
END = {'10k': 0.002, '100k': 0.00005}   # end resistance as a share of the value: 20 ohm for the slider (Bourns), 5 ohm for the small pot (Alpha)
REGULATOR = (4.75, 5.0, 5.25)      # UA78L05AC over its whole load, supply and temperature range
DROPOUT = 1.7                      # typical; there is no limit


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def value(text: str) -> float:
    number, unit = re.match(r'([\d.]+)([pnukM]?)', text).groups()
    return float(number) * {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'k': 1e3, 'M': 1e6, '': 1}[unit]


def circuit_digest() -> str:
    """Hash of everything the results are built from: values, nets, models and these scripts."""
    parts = {r: p['value'] for r, p in spec.placed().items()}
    nets = sorted((r, p, n or '') for (r, p), n in spec.nets().items())
    return sha(json.dumps([parts, nets, *(sha((HERE / f).read_bytes()) for f in ('diodes.lib', 'run.py'))]).encode())


def fetch(model: dict) -> bytes:
    path = CACHE / model['sha256'][:16]
    stored = path.exists()
    if stored:
        data = path.read_bytes()
    else:
        request = urllib.request.Request(model['url'], headers={'User-Agent': 'Mozilla/5.0'})
        data = urllib.request.urlopen(request, timeout=60).read()
    if sha(data) != model['sha256']:
        raise SystemExit(f'{model["part"]}: the file differs from the recorded hash; review the new revision')
    if not stored:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def models() -> Path:
    text = zipfile.ZipFile(io.BytesIO(fetch(OPAMP))).read(OPAMP['file'])
    if sha(text) != OPAMP['file_sha256']:
        raise SystemExit('the TI op amp model file differs from the recorded hash')
    patched, count = NOISE.subn(NOISELESS, text.decode('latin-1').replace('\r\n', '\n'))
    if count != 1:
        raise SystemExit('the noise generator patch does not apply')
    out = CACHE / 'opamp.lib'
    out.write_text(patched, encoding='latin-1')
    return out


LIBRARY: list[Path] = []
PLACED, NETS = spec.placed(), spec.nets()


def node(net: str | None) -> str:
    return '0' if net == spec.GND else {'+5V': 'p5v', '-5V': 'n5v'}.get(spec.plain(net or ''), spec.plain(net or 'nc').lower())


def at(ref: str, pin: str) -> str:
    return node(NETS[ref, pin]) if NETS[ref, pin] else f'nc_{ref}_{pin}'.lower()


JACK = {name: ref for ref, (name, _) in spec.JACKS.items()}
OUTS = tuple(spec.JACKS[r][0] for r in spec.OUTPUTS)
INS = tuple(spec.JACKS[r][0] for r in spec.INPUTS)
HOME = {**{f'V {n}': 0.0 for n in spec.CHANNELS}, **{f'ATTEN {n}': 1.0 for n in spec.CHANNELS}, 'ATTEN OFFSET': 0.5}
SECTIONS = {'OPA4197IDR': spec.QUAD, 'OPA2197IDR': spec.DUAL}
AMPS = {at(ref, pins[0]): (ref, unit) for ref, p in PLACED.items() if p['MPN'] in SECTIONS for unit, pins in SECTIONS[p['MPN']].items()}
MIN_BUS, MAX_BUS = 11.4, 12.6
CLOSED, OPEN = 0.02, 1e12          # contact resistance at first, data sheet limit; insulation is 1 Gohm or more
CONTACT = 1e-12                    # assumed capacitance of an open contact; the maker prints none


def deck(control: str, knobs=None, sources=None, bus=12.0, celsius=25.0, position=2, reference=5.0, offsets=None, cable=0.0, load=100e3, force=None, contact=CONTACT,
         flip=None, loop=None, exact=(), tweaks=None, strays=None, end=None, ramp=None, ideal=False) -> str:
    """knobs: travel 0 to 1 by name, 1 is up or clockwise; sources: SPICE source text by input jack name; position: channel that the switch chooses;
    flip: {1 or 3: PWL points of a control voltage} instead of position, 1 V is a closed contact of 1 ohm and 0 V an open one of 1 Gohm; reference: output of the 5 V regulator;
    offsets: {op amp output node: V}; force: {output jack name: source text} for a cable from something stronger; contact: F across each open contact;
    loop: output node of the amplifier that gets the loop gain sources; exact: output nodes of the op amps that use the TI model; tweaks:
    {reference: factor}; strays: {(node, node): F}; end: end resistance of all pots as a share; ramp: source text of both bus rails as a function of
    the volts of a rail; ideal: VCC and VEE from ideal sources, without header, diodes and fuses."""
    knobs, sources, tweaks = HOME | (knobs or {}), dict.fromkeys(INS, 'DC 0') | (sources or {}), tweaks or {}
    ohms = lambda ref: tweaks.get(ref, 1) * value(PLACED[ref]['value'])
    # Gear: trapezoidal integration collapses on the op amp model's 1 F internal nodes (found in tzdm-ao).
    lines = ['* tzdm-sel-v', f'.include "{LIBRARY[0]}"', f'.include "{HERE / "diodes.lib"}"', MODELS, f'.options method=gear abstol=1e-12 reltol=1e-4 temp={celsius:g}']
    if ideal:
        lines += [f'VCCI vcc 0 DC {bus - 0.4:g}', f'VEEI vee 0 DC {0.4 - bus:g}']
    else:
        wave = lambda volt: ramp(volt) if ramp else f'DC {volt:g}'
        lines += [f'VBUSP pos_raw 0 {wave(bus)}', f'VBUSM neg_raw 0 {wave(-bus)}']
    for ref, p in PLACED.items():
        kind, one, two = p['MPN'], at(ref, '1') if (ref, '1') in NETS else '', at(ref, '2') if (ref, '2') in NETS else ''
        if ideal and (ref[0] == 'F' or kind == 'SS14-E3/61T'):
            continue
        if ref in spec.JACKS:
            name, tip = spec.JACKS[ref][0], at(ref, 'T')
            if name in INS:
                lines.append(f'VJ{ref} {tip} 0 {sources[name]}')
            elif name in (force or {}):
                lines.append(f'VJ{ref} {tip} 0 {force[name]}')
            else:
                lines += [f'RL{ref} {tip} 0 {load:g}', *([f'CL{ref} {tip} 0 {cable:g}'] if cable else [])]
        elif ref in spec.TOGGLES:
            for channel, pin in ((1, '1'), (3, '3')):
                a, common = at(ref, pin), at(ref, '2')
                if flip:
                    lines += [f'VFLIP{channel} flip{channel} 0 PWL({flip[channel]})', f'B{ref}{pin} {a} {common} I=v({a},{common})*pwr(10, 9*(v(flip{channel})-1))']
                else:
                    lines.append(f'R{ref}{pin} {a} {common} {CLOSED if position == channel else OPEN:g}')
                lines += [f'C{ref}{pin} {a} {common} {contact:g}'] if contact else []
        elif ref[:2] == 'RV':
            travel, total = knobs[spec.POTS[ref][0]], ohms(ref)
            stop = max(END[p['value'].split()[0]] if end is None else end, 1e-9)
            travel = min(max(travel, stop), 1 - stop)
            lines += [f'R{ref}A {one} {two} {total * travel:g}', f'R{ref}B {two} {at(ref, "3")} {total * (1 - travel):g}']
            if ref in spec.LAMPS:
                lines.append(f'D{ref} {at(ref, "B")} {at(ref, "E")} D_LAMP')
        elif ref == 'P1':
            continue
        elif ref[0] in 'RC':
            lines.append(f'{ref} {one} {two} {ohms(ref):.8g}')
        elif ref[0] == 'F':
            lines.append(f'R{ref} {one} {two} {FUSE_R}')
        elif kind == 'SS14-E3/61T':
            lines.append(f'D{ref} {two} {one} D_SS14_TYP')
        elif kind == 'BAV99,215':
            lines += [f'D{ref}A {one} {at(ref, "3")} D_BAV99_TYP', f'D{ref}B {at(ref, "3")} {two} D_BAV99_TYP']
        elif kind == 'UA78L05ACDR':
            # An ideal source that follows its supply below its dropout. It takes the load current and its own 6 mA (limit) from the supply.
            supply, out = at(ref, '8'), at(ref, '1')
            lines += [f'BREG reg_i 0 V=min(max(v({supply})-{DROPOUT}, 0), {reference})', 'VREGI reg_i reg_o DC 0', f'RREGO reg_o {out} 0.1', f'BREGS {supply} 0 I=max(i(VREGI), 0)+6m*min(max(v({supply})/7, 0), 1)', f'CREG{ref} {supply} 0 1n']
        elif kind in SECTIONS:
            for unit, pins in SECTIONS[kind].items():
                o, i, q = (at(ref, x) for x in pins)
                own, plus, tag = f'{o}_amp' if loop == o else o, f'{o}_plus', f'{ref}{unit}'
                lines += [f'VOS{tag} {plus} {q} DC {(offsets or {}).get(o, 0):g}', f'X{tag} {plus} {i} vcc vee {own} {"OPAx197" if o in exact else "SIMPLE"}']
                if loop == o:
                    lines += [f'VINJ {own} {o} DC 0 AC 1', f'IINJ 0 {o} DC 0 AC 0']
        else:
            raise SystemExit(f'no model for {ref} {kind}')
    lines += [f'CSTRAY{n} {a} {b} {farad:g}' for n, ((a, b), farad) in enumerate((strays or {}).items())]
    return '\n'.join([*lines, '.control', 'set numdgt=12', control, '.endc', '.end']) + '\n'


def spice(text: str, seconds: float = 300) -> list:
    """Rows of numbers of every out* file that the deck wrote with wrdata."""
    with tempfile.TemporaryDirectory() as d:
        # optran: the last resort of the operating point search. Its default of 10 us ends before the op amps have settled.
        (Path(d) / '.spiceinit').write_text('set ngbehavior=psa\nset num_threads=1\nset noaskquit\noptran 1 1 1 1u 5m 0\n')
        (Path(d) / 'deck.cir').write_text(text)
        r = subprocess.run(['ngspice', '-b', 'deck.cir'], cwd=d, capture_output=True, text=True, timeout=seconds, stdin=subprocess.DEVNULL, env=dict(os.environ, HOME=d))
        files = sorted(Path(d).glob('out*'))
        if not files or re.search(r'(?m)^Error|Timestep too small|aborted', r.stdout + r.stderr):
            raise RuntimeError('ngspice failed:\n' + (r.stdout + r.stderr)[-2500:])
        return [np.loadtxt(f, ndmin=2) for f in files]


# --- measurements -------------------------------------------------------------------------------------------------------------------

R = {r: value(p['value']) for r, p in PLACED.items() if r[0] in 'RC' and r[1] != 'V'}
EXACT = [r for r in R if r[0] == 'R' and PLACED[r]['value'].endswith('0.1%')]
VOS = 100e-6                       # OPA4197 and OPA2197 input offset, limit at 25 C
CLICK = 0.10                       # Alpha: at the mechanical middle, where the click is, the wiper stands at 40 to 60 % of the resistance


def _between(a: str, b: str, kind='R') -> str:
    found = [r for r in R if r[0] == kind and {at(r, '1'), at(r, '2')} == {a, b}]
    assert len(found) == 1, (a, b, found)
    return found[0]


def point(what: str, **kw):
    """Node voltages and currents with every source at its DC value."""
    return spice(deck(f'op\nwrdata out {what}', **kw))[0][0, 1::2]


def tran(what: str, step: float, stop: float, start: float = 0.0, **kw):
    d = spice(deck(f'tran {step:g} {stop:g} {start:g} {step:g}\nwrdata out {what}', **kw))[0]
    return d[:, 0], d[:, 1::2]


def response(what: str, hertz=(1e3, 10e3), **kw):
    """Complex node voltages, one row for each frequency."""
    rows = []
    for d in spice(deck('\n'.join(f'ac lin 1 {f:g} {f:g}\nwrdata out{n:03d} {what}' for n, f in enumerate(hertz)), ideal=True, **kw)):
        rows.append(d[0, 1::3] + 1j * d[0, 2::3])
    return np.array(rows)


def spread(run, what: str, **kw):
    """(nominal, sum of the changes by every 0.1 % resistor at its limit and every op amp offset at its limit)."""
    cases = [{}] + [{'tweaks': {r: 1.001}} for r in EXACT] + [{'offsets': {o: VOS}} for o in AMPS]
    rows = np.array(run(lambda c: point(what, ideal=True, **kw | c), cases))
    return rows[0], np.abs(rows[1:] - rows[0]).sum(axis=0)


def margin(out: str, strays=None, **kw) -> float:
    """Phase margin in degrees of the loop around one op amp with the TI model, by Middlebrook's double injection at its output.

    Of the strays only those at the pins of this op amp count: with all of them the model finds no operating point."""
    ref, unit = AMPS[out]
    pins = {at(ref, p) for p in SECTIONS[PLACED[ref]['MPN']][unit]} - {'0'}
    kw['strays'] = {k: v for k, v in (strays or {}).items() if pins & set(k)}
    control = (f'ac dec 100 3k 100meg\nlet tv=-v({out}_amp)/v({out})\nwrdata out1 tv\nalter vinj ac=0\nalter iinj ac=1\n'
               'ac dec 100 3k 100meg\nlet ti=-i(vinj)/(i(vinj)+1)\nwrdata out2 ti')
    knobs = HOME | kw.pop('knobs', {})
    for shift in (0, 0.03, -0.03, 0.07, 0.12, -0.1, 0.2):              # the TI model misses some operating points; another slider voltage finds one
        moved = {k: min(max(v + (shift if k[0] == 'V' else 0), 0), 1) for k, v in knobs.items()}
        try:
            a, b = spice(deck(control, loop=out, exact={out}, ideal=True, knobs=moved, **kw), 60)
            break
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
    else:
        raise RuntimeError(f'loop at {out} with {kw}: no operating point')
    tv, ti = a[:, 1] + 1j * a[:, 2], b[:, 1] + 1j * b[:, 2]
    loop = (tv * ti - 1) / (tv + ti + 2)
    phase = np.degrees(np.unwrap(np.angle(loop)))
    below = np.where(np.abs(loop) < 1)[0]
    if not len(below) or not below[0]:
        raise RuntimeError(f'{out}: no crossover')
    phase -= 360 * round(phase[0] / 360)
    return float(phase[below[0]] + 180)


# --- gates --------------------------------------------------------------------------------------------------------------------------

GATES: list = []
CHANNELS = spec.CHANNELS
CABLES = (0.0, 100e-12, 330e-12, 1e-9, 2.2e-9, 4.7e-9, 10e-9)
others = lambda n: [k for k in CHANNELS if k != n]


def gate(limit: str):
    def add(function):
        GATES.append((function.__name__, limit, function))
        return function
    return add


def rounded(rows, digits=1):
    return [round(float(x), digits) for x in rows]


db = lambda x: 20 * np.log10(np.abs(x))


@gate('OFFSET empty, 100 k on every output: MAIN is higher than the chosen OUT by the loss of the 1.5 k resistor of OUT, within 0.5 mV; the largest error of 0.1 % resistors and op amps is stated')
def main_against_out(run):
    ohm = R[_between('v1', 'out1')]
    def one(n):
        nominal, worst = spread(run_inline, f'v(main) v(out{n}) v(main)-v(out{n}) v(main)-v(v{n})', position=n, knobs={f'V {n}': 1.0}, end=0)
        return nominal, worst
    run_inline = lambda f, items: [f(x) for x in items]
    rows = run(one, CHANNELS)
    volts = [(n, x, i) for n in CHANNELS for x in (0.0, 0.5, 1.0) for i in (-5, 0, 5)]
    def rest(c):
        n, x, i = c
        main, out = point(f'v(main) v(out{n})', ideal=True, position=n, knobs={f'V {n}': x}, sources={f'IN {n}': f'DC {i}'})
        return float(main - out * (1 + ohm / 100e3))
    residue = max(map(abs, run(rest, volts)))
    return residue < 0.5e-3, {'MAIN and OUT at V 5 V': rounded(rows[0][0][:2], 4), 'MAIN minus OUT, mV': round(1e3 * rows[0][0][2], 1), 'the same as a share, %': round(100 * rows[0][0][2] / rows[0][0][0], 2),
                              'not explained by the resistor, mV': round(1e3 * residue, 3), 'more or less by 0.1 % resistors and op amp offsets, MAIN against the voltage in front of the OUT resistor, mV': round(1e3 * max(r[1][3] for r in rows), 1)}


@gate('lower end 0 V within 20 mV and never below -20 mV; upper end 5 V within the 5 % of the regulator plus 2 %, at MAIN; OUT is lower by its resistor')
def slider_ends(run):
    found, low, high = {}, [], []
    cases = [(x, volt, end) for x in (0.0, 1.0) for volt in REGULATOR for end in (0, None)]
    for (x, volt, end) in cases:
        nominal, worst = spread(run, 'v(main) v(out2)', position=2, reference=volt, knobs={'V 2': x}, end=end)
        (high if x else low).extend((nominal[0] - worst[0], nominal[0] + worst[0]))
        if volt == 5.0 and end is None:
            found[f'V {"up" if x else "down"}, MAIN and OUT 2 into 100 k, V'] = rounded(nominal, 4)
            found[f'V {"up" if x else "down"}, more or less by resistors and offsets, mV'] = round(1e3 * worst[0], 1)
    half = point('v(main)', ideal=True, knobs={'V 2': 0.5})[0]
    return max(map(abs, low)) <= 0.02 and min(low) >= -0.02 and 5 * 0.93 <= min(high) and max(high) <= 5 * 1.07, found | {
        'lower end, extremes, mV': rounded((1e3 * min(low), 1e3 * max(low))), 'upper end, extremes, V': rounded((min(high), max(high)), 3), 'half travel, V': round(float(half), 3),
        'note': 'half travel is lower than 2.5 V because the 100 k resistor loads the 10 k track'}


# The path has three stages with a gain set by 0.1 % resistors, and each can be off by 0.2 %; the offsets of its op amps and the ends of the pot add less than 0.1 %.
@gate('x1, 0 and x-1 at MAIN within 0.7 % of the input, the sum of all resistor tolerances on the path; the error of the click position is stated')
def attenuverters(run):
    found, worst_error = {}, 0.0
    for name, jack, what in (('ATTEN 2', 'IN 2', 'v(main)'), ('ATTEN OFFSET', 'OFFSET', 'v(main)')):
        for x, gain in ((0.0, -1), (0.5, 0), (1.0, 1)):
            nominal, worst = spread(run, what, position=2, knobs={name: x}, sources={jack: 'DC 5'})
            nominal = nominal - point(what, ideal=True, position=2, knobs={name: x})           # the lower end of the slider adds 10 mV
            error = abs(nominal[0] - 5 * gain) + worst[0]
            worst_error = max(worst_error, error / 5)
            found[f'{name}, x{gain}: volts from 5 V, and more or less, mV'] = [round(float(nominal[0]), 4), round(1e3 * worst[0], 1)]
    off = point('v(main)', ideal=True, knobs={'ATTEN 2': 0.5 + CLICK}, sources={'IN 2': 'DC 5'})[0]
    return worst_error <= 0.007, found | {'worst error, % of the input': round(100 * worst_error, 2), 'at the click with the wiper at 60 % of the track, the limit of the pot, V from 5 V': round(float(off), 2),
                                          'note': 'the resistors of the attenuverter are exact, the click is not: the pot decides how much is left there. Bench item'}


@gate('stated, no limit: audio at MAIN with the ATTEN knob exactly in the middle, against the knob at x1')
def centre_leak(run, strays=None):
    first, second = _between('in2', 'a2_fb', 'C'), _between('a2', 'a2_fb', 'C')
    cases = {'equal capacitors': {}, 'capacitors 5 % apart from their values, one way': {first: 1.05, second: 0.95}, 'the other way': {first: 0.95, second: 1.05}, 'without the capacitor across the input resistor': {first: 1e-6}}
    level = lambda kw: db(response('v(main)', position=2, strays=strays, sources={'IN 2': 'DC 0 AC 1'}, **kw)[:, 0])
    rows = run(level, [{'knobs': {'ATTEN 2': 0.5}, 'tweaks': t} for t in cases.values()])
    return True, {'at 1 kHz and 10 kHz, dB': {n: rounded(r) for n, r in zip(cases, rows)}}


@gate('-60 dB or less at 10 kHz for each channel that is not chosen, in every position, with 1 pF across an open contact')
def unchosen(run, strays=None):
    def one(c):
        position, source, strays, contact = c
        kw = {'position': position, 'sources': {f'IN {source}': 'DC 0 AC 1'}, 'strays': strays, 'contact': contact}
        return db(response('v(main)', **kw)[:, 0])
    cases = [(p, s) for p in CHANNELS for s in others(p)]
    rows = dict(zip(cases, run(lambda c: one((*c, strays, CONTACT)), cases)))
    each = run(lambda farad: float(one((2, 1, {}, farad))[1]), (1e-12, 2e-12, 3e-12, 4e-12))
    return max(r[1] for r in rows.values()) <= -60, {
        **{f'position {p}, channel {s}, at 1 kHz and 10 kHz, dB': rounded(r) for (p, s), r in rows.items()},
        'position 2 at 10 kHz with 1, 2, 3 and 4 pF across the contact, dB': rounded(each), 'tracks': 'included' if strays else 'not included; test/stray.py of the board adds the capacitance of its tracks and repeats this gate'}


@gate('0.5 dB or less from an IN to MAIN and to its OUT at 10 kHz, against 100 Hz')
def loss(run):
    def one(c):
        jack, knob, x, n = c
        rows = np.abs(response(f'v(main) v(out{n})', (100, 10e3, 20e3), position=n, knobs={knob: x}, sources={jack: 'DC 0 AC 1'}))
        return [float(v) for v in db(rows[1:, 0] / rows[0, 0])] + ([float(db(rows[1, 1] / rows[0, 1]))] if jack != 'OFFSET' else [])
    cases = [(f'IN {n}', f'ATTEN {n}', x, n) for n in CHANNELS for x in (0.0, 1.0)] + [('OFFSET', 'ATTEN OFFSET', x, 2) for x in (0.0, 1.0)]
    rows = dict(zip([(c[0], c[2]) for c in cases], run(one, cases)))
    return min(r[0] for r in rows.values()) >= -0.5, {f'{j}, x{1 if x else -1}: MAIN at 10 kHz and 20 kHz{"" if j == "OFFSET" else ", OUT at 10 kHz"}, dB': rounded(r, 2) for (j, x), r in rows.items() if j in ('IN 2', 'IN 1', 'OFFSET')}


@gate('45 degrees or more around every op amp, with 0 to 10 nF at every output; the amplifier under test uses the TI model')
def loops(run, strays=None):
    knobs = {'V 1': 0.4, 'V 2': 0.4, 'V 3': 0.4}
    cases = {o: (o, {'knobs': knobs, 'cable': 1e-9}) for o in AMPS if o != 'main_d'}
    cases |= {f'v1, {c * 1e9:g} nF at its OUT': ('v1', {'knobs': knobs, 'cable': c}) for c in (0.0, 10e-9)}
    cases |= {f'main_d, {c * 1e9:g} nF at MAIN': ('main_d', {'knobs': knobs, 'cable': c}) for c in CABLES}
    cases |= {'main_d, 1 k at MAIN': ('main_d', {'knobs': knobs, 'load': 1e3}), 'buf, position 1': ('buf', {'knobs': knobs, 'position': 1})}
    cases |= {f'{o}, dark lamp': (o, {'knobs': {'V 1': 0.0}, 'sources': {'IN 1': 'DC -3'}}) for o in ('l1_b',)}
    cases |= {f'a1, knob at x{g}': ('a1', {'knobs': knobs | {'ATTEN 1': x}}) for x, g in ((0.0, -1), (0.5, 0))}
    rows = dict(zip(cases, run(lambda c: round(margin(c[0], strays=strays, **c[1]), 1), cases.values())))
    return min(rows.values()) >= 45 and set(AMPS) == {c[0] for c in cases.values()}, {'phase margin, degrees': rows}


@gate('25 % overshoot or less after a step of 1 V, with 0 to 10 nF at MAIN and at OUT, both op amp models')
def overshoot(run):
    def one(c):
        out, farad, exact = c
        source = {'IN 2': 'PULSE(0 1 10u 10n 10n 1 2)'}
        t, y = tran(f'v({out})', 2e-8 if farad < 1e-9 else 1e-7, 500e-6, ideal=True, position=2, sources=source, cable=farad, exact=exact, knobs={'V 2': 0.2})
        v = y[:, 0]
        first, last = v[t < 9e-6][-1], v[-1]
        settled = np.where(np.abs(v - last) > 0.01 * abs(last - first))[0]
        return round(100 * float((v.max() - last) / (last - first)), 1), round(1e6 * float(t[settled[-1]]) - 10, 1)
    cases = [(out, c, exact) for out in ('main', 'out2') for c in CABLES for exact in ((), ('main_d',) if out == 'main' else ('v2',))]
    rows = dict(zip(cases, run(one, cases)))
    return max(r[0] for r in rows.values()) <= 25, {f'{"MAIN" if out == "main" else "OUT"}, {c * 1e9:g} nF: % and us to within 1 %, simple model then TI model': [list(rows[out, c, ()]), list(rows[out, c, e])]
                                                   for (out, c, e) in cases if e}


@gate('one output shorted to GND, or on +12 V or -12 V: the others move by 1 mV or less; every part inside its ratings at a 12.6 V bus')
def shorted(run):
    kw = {'bus': MAX_BUS, 'position': 1, 'knobs': {'V 1': 0.6, 'V 2': 0.3, 'V 3': 0.9}, 'sources': {'IN 2': 'DC -4'}}
    nets = ' '.join(f'v({node(spec.JACKS[JACK[o]][1])})' for o in OUTS)
    calm = point(nets, **kw)
    cases = list(itertools.product(OUTS, (0, 12, -12)))
    def one(c):
        name, volt = c
        moved = np.abs(point(nets, **kw, force={name: f'DC {volt}'}) - calm)
        return max(m for o, m in zip(OUTS, moved) if o != name)
    # OUT 1 is in front of MAIN when channel 1 is chosen, but MAIN takes the voltage before the resistor of OUT 1.
    moved = max(run(one, cases))
    ohm = R[_between('main_d', 'main')] * 0.99
    # The op amp at one rail, 12 V of the other sign at the jack. The op amp loses 1 V at this current (data sheet Figures 14 and 15).
    against = (MAX_BUS - 0.35 - 1 + 12) / ohm
    short = (MAX_BUS - 0.35 - 0.5) / ohm
    return moved <= 1e-3 and against < 65e-3 and against ** 2 * ohm < 0.5, {
        'largest change of another output, mV': round(1e3 * float(moved), 3), 'shorted output with the op amp at its rail, mA': round(1e3 * short, 1), 'against 12 V of the other sign, mA': round(1e3 * against, 1),
        'output resistor then, mW of 500': round(1e3 * against ** 2 * ohm), 'note': 'the op amp model has a fixed supply rejection; the ground of the bus is ideal'}


@gate('+12 V and -12 V at every input at once, module on and off, 12.6 V bus: op amp inputs 10 mA or less, pots 50 mW or less')
def overvoltage(run):
    plus = [n for n in ('a1_p', 'a2_p', 'a3_p', 'ao_p')]
    minus = [n.replace('_p', '_fb') for n in plus]
    def one(c):
        bus, volt, travel = c
        knobs = {k: travel for k in HOME if k.startswith('ATTEN')}
        return np.abs(point(' '.join(f'v({n})' for n in (*plus, *minus)), bus=bus, knobs=knobs, sources=dict.fromkeys(INS, f'DC {volt}'))).max()
    rows = run(one, list(itertools.product((MAX_BUS, 0.0), (-12, 12), (0.0, 1.0))))
    # With the module off its inputs can be held near GND by their protection diodes, so the resistors alone set the current.
    series, sense, track = R[_between('w1', 'a1_p')], R[_between('in1', 'a1_fb')], value(PLACED['RV4']['value'])
    into = 12 / series, 12 / sense
    heat = 12 ** 2 / (track * 0.8)                                              # 20 % tolerance of the track
    return max(into) <= 10e-3 and heat <= 0.05 and max(rows) <= 12.01, {'largest voltage at an op amp input in the simulation, V': round(float(max(rows)), 2), 'into an input with the module off, mA': rounded((1e3 * x for x in into), 2),
                                                                       'pot, mW of 50': round(1e3 * heat, 1), 'into an input jack, mA': round(12e3 * (1 / (0.8 * track) + 1 / sense), 2)}


@gate('MAIN and OUT clip without a change of sign and without falling back, with IN up to 10 V, V at 5 V and OFFSET at 5 V or 10 V')
def clipping(run):
    grid = np.linspace(-10, 10, 41)
    def one(c):
        volt, offset, bus = c
        return point('v(main) v(out2)', bus=bus, knobs={'V 2': 1.0, 'ATTEN OFFSET': 1.0}, sources={'IN 2': f'DC {volt}', 'OFFSET': f'DC {offset}'})
    found, good = {}, True
    for offset, bus in ((5, 12.0), (10, 12.0), (-10, 12.0), (5, MIN_BUS)):
        rows = np.array(run(one, [(v, offset, bus) for v in grid]))
        good &= bool((np.diff(rows, axis=0) >= -1e-3).all())
        found[f'OFFSET {offset} V, bus {bus:g} V: MAIN and OUT at IN -10, 0, 5 and 10 V'] = [rounded(rows[i], 2) for i in (0, 20, 30, 40)]
    t, y = tran('v(main) v(out2)', 1e-6, 4e-3, 2e-3, knobs={'V 2': 1.0, 'ATTEN OFFSET': 1.0}, sources={'IN 2': 'SIN(0 10 1k)', 'OFFSET': 'DC 5'})
    good &= bool((y[:, 0] > -0.05).all())                                       # the sum is 0 to 20 V and never negative
    found['sine of 10 V at 1 kHz, sum 0 to 20 V: MAIN from and to, V'] = rounded((y[:, 0].min(), y[:, 0].max()), 2)
    return good, found


@gate('while the lever moves, MAIN stays between the voltages of the channels it passes, within 2 % of the step; 1 to 3 passes channel 2')
def switching(run):
    levels = {1: ('DC 5', 5.0), 2: ('DC 1', 1.0), 3: ('DC -4', -4.0)}
    bounce = lambda close, start: ' '.join(f'{start + n * 50e-6:g} {close if n % 2 == 0 else 1 - close:g} {start + n * 50e-6 + 49e-6:g} {close if n % 2 == 0 else 1 - close:g}' for n in range(5))
    def track(first, last, begin):
        """Control voltage of a contact: opens or closes at begin, with bounce."""
        return f'0 {first} {begin - 1e-6:g} {first} ' + (bounce(last, begin) if first != last else f'{begin:g} {last}') + f' 8m {last}'
    moves = {'1 to 2': (track(1, 0, 1e-3), track(0, 0, 1e-3), (1, 2)), '2 to 1': (track(0, 1, 1e-3), track(0, 0, 1e-3), (2, 1)), '1 to 3': (track(1, 0, 1e-3), track(0, 1, 4e-3), (1, 2, 3)), '3 to 1': (track(0, 1, 4e-3), track(1, 0, 1e-3), (3, 2, 1))}
    def one(c):
        (a, b, passed), farad = c
        t, y = tran('v(main)', 2e-7, 6e-3, ideal=True, flip={1: a, 3: b}, cable=farad, sources={f'IN {n}': text for n, (text, _) in levels.items()})
        v, volts = y[:, 0], [levels[n][1] for n in passed]
        middle = v[(t > 3e-3) & (t < 3.9e-3)]
        step = max(volts) - min(volts)
        return max(float(v.max()) - max(volts), min(volts) - float(v.min()), 0) / step, float(middle.mean()), float(v[-1])
    cases = [(m, c) for m in moves.values() for c in (0.0, 1e-9)]
    rows = dict(zip([(m, c) for m in moves for c in (0.0, 1e-9)], run(one, cases)))
    return max(r[0] for r in rows.values()) <= 0.02 and all(abs(rows[m, 0.0][1] - 1.0) < 0.01 for m in ('1 to 3', '3 to 1')), {
        **{f'{m}, {c * 1e9:g} nF: outside of the levels, % of the step': round(100 * r[0], 2) for (m, c), r in rows.items()}, 'MAIN between the contacts on the way from 1 to 3, V (channel 2 is at 1 V)': round(rows['1 to 3', 0.0][1], 3),
        'note': 'contacts with five bounces of 50 us. The step itself is heard as a click with audio: bench item'}


@gate('70 mA or less per rail by data sheet maxima with all lamps bright, below the 120 mA hold current of the fuse at 50 C')
def supply_current(run):
    bright = {'knobs': {f'V {n}': 1.0 for n in CHANNELS}, 'sources': dict.fromkeys(INS, 'DC 0')}
    drive = lambda kw: [1e3 * abs(float(x)) for x in point('i(vbusp) i(vbusm)', **kw)]
    dark, lit = drive({'knobs': dict.fromkeys(HOME, 0.0)}), drive(bright)
    loud = drive(bright | {'sources': {f'IN {n}': 'DC 10' for n in CHANNELS} | {'OFFSET': 'DC 0'}})
    # The simple model draws no supply current of its own, and gives its output current from GND.
    lamp = [1e3 * abs(float(point(f'v(l{n}_e)', **bright)[0])) / R[_between(f'l{n}_e', '0')] for n in CHANNELS]
    peak = [1e3 * abs(float(point(f'v(l{n}_e)', sources={f'IN {n}': 'DC 10'}, knobs={f'V {n}': 1.0})[0])) / R[_between(f'l{n}_e', '0')] for n in CHANNELS]
    slider = 3 * 5.0 / 10 + 5e3 / R[_between('p5v', 'n5v_fb')]                 # what the -5 V inverter sinks, from GND to the negative rail
    regulator = (3.6, 6.0)                                                      # own current, typical and limit
    amp = (1.0, 1.5)                                                            # OPA4197 and OPA2197 per amplifier, typical at 25 C and limit over temperature
    rows = {k: (14 * amp[i] + regulator[i] + 0.1 + sum(lamp), 14 * amp[i] + slider) for i, k in enumerate(('typical', 'limit'))}
    worst = 14 * amp[1] + regulator[1] + 0.1 + sum(peak), 14 * amp[1] + slider + sum(peak)
    drop = lambda ma: ma * 1e-3 * FUSE_R + 0.35
    return max(worst) <= 70, {'all lamps bright at 5 V, typical, +12 V and -12 V, mA': rounded(rows['typical']), 'the same with data sheet limits, mA': rounded(rows['limit']), 'one lamp at 5 V and at the clipping level, mA': [round(lamp[0], 2), round(peak[0], 2)],
                              'every channel at the clipping level, with data sheet limits, mA': rounded(worst), 'fuse and Schottky then, V': round(drop(max(worst)), 2),
                              'note': 'without load at the jacks; each shorted output adds up to 8 mA to one rail'}


@gate('lamps: 0.2 mA or less at 0 V, 1.8 to 2.8 mA at 5 V, and 10 mA or less at every extreme; dark below 0 V')
def lamps(run):
    ohm = R[_between('l1_e', '0')]
    amps = lambda kw: 1e3 * float(point('v(l1_e)', bus=MAX_BUS, **kw)[0]) / ohm
    rows = {name: amps(kw) for name, kw in {'V down': {}, 'V in the middle': {'knobs': {'V 1': 0.5}}, 'V up': {'knobs': {'V 1': 1.0}}, 'IN 10 V and V up': {'knobs': {'V 1': 1.0}, 'sources': {'IN 1': 'DC 10'}}, 'IN -5 V': {'sources': {'IN 1': 'DC -5'}}}.items()}
    return rows['V down'] <= 0.2 and 1.8 <= rows['V up'] <= 2.8 and max(map(abs, rows.values())) <= 10 and rows['IN -5 V'] <= 0, {f'{k}, mA': round(v, 3) for k, v in rows.items()} | {
        'note': 'a current below zero flows through the diode and the lamp is dark. The brightness is a bench item'}


@gate('power-up with ramps of 1, 10 and 100 ms, one rail 5 ms late, and a gap of 20 ms: the outputs settle to the same voltages, no latch-up')
def ramps(run):
    kw = {'knobs': {'V 1': 0.8, 'V 2': 0.5, 'V 3': 0.2}, 'position': 1}
    nets = 'v(main) v(out1) v(out2) v(out3) v(n5v)'
    still = point(nets, **kw)
    def one(c):
        ms, order = c
        s, stop = ms * 1e-3, {1: 40e-3, 10: 60e-3, 100: 200e-3}[ms]
        lag = {'together': (0, 0), '+12 V first': (0, 5e-3), '-12 V first': (5e-3, 0)}[order]
        wave = lambda volt: f'PWL(0 0 {lag[volt < 0] + 1e-6:g} 0 {lag[volt < 0] + s:g} {volt:g})'
        t, y = tran(nets, min(s / 200, 2e-5), stop, ramp=wave, **kw)
        moving = np.where(np.abs(y - still).max(axis=1) > 0.02)[0]
        return float(np.abs(y[-1] - still).max()), float(t[moving[-1]] - max(lag) - s), float(np.abs(y).max())
    rows = run(one, [(ms, o) for ms in (1, 10, 100) for o in (('together', '+12 V first', '-12 V first') if ms < 100 else ('together',))])
    t, y = tran(nets, 2e-5, 60e-3, ramp=lambda volt: f'PWL(0 {volt:g} 10m {volt:g} 11m 0 31m 0 32m {volt:g})', **kw)
    gap = float(np.abs(y[-1] - still).max())
    return max(*(r[0] for r in rows), gap) < 0.02, {'largest difference from the settled state, mV': round(1e3 * max(*(r[0] for r in rows), gap), 2), 'settled after the end of the ramp, ms': round(1e3 * max(0, *(r[1] for r in rows)), 1),
                                                   'largest output voltage on the way, V': round(max(r[2] for r in rows), 2),
                                                   'note': 'the models of the chips are ideal below their supply range: real start-up and one missing rail stay bench items'}


def build(only: list[str]) -> dict:
    LIBRARY[:] = [models()]
    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        def run(function, items):
            return list(pool.map(function, items))
        out = {}
        for name, limit, function in GATES:
            if only and name not in only:
                continue
            start = time.monotonic()
            ok, found = function(run)
            out[name] = {'limit': limit, 'status': 'PASS' if ok else 'FAIL', 'found': found}
            print(f'{out[name]["status"]} {name}: {json.dumps(found)} ({time.monotonic() - start:.0f} s)', flush=True)
    return {'circuit_sha256': circuit_digest(),
            'models': [{k: OPAMP[k] for k in ('part', 'title', 'url', 'sha256')}],
            'conditions': 'Digital simulation; nothing was measured. The op amps are a simple 10 MHz model fitted to the data sheet. In the phase margin gate and '
                          'in half of the overshoot gate the amplifier under test uses the TI model. The diodes are fits to the data sheets.', 'gates': out}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('gates', nargs='*', help='run only these gates and do not write results.json')
    options = parser.parse_args()
    if options.check:
        found = json.loads(RESULTS.read_text())
        failed = [k for k, v in found['gates'].items() if v['status'] != 'PASS']
        if found['circuit_sha256'] != circuit_digest() or failed:
            print(f'FAIL: failed gates {failed}, or the results belong to another circuit; run sim/run.py')
            return 1
        print(f'PASS: {len(found["gates"])} recorded gates belong to this circuit')
        return 0
    found = build(options.gates)
    if not options.gates:
        RESULTS.write_text(json.dumps(found, indent=1) + '\n')
    return any(g['status'] != 'PASS' for g in found['gates'].values())


if __name__ == '__main__':
    raise SystemExit(main())
