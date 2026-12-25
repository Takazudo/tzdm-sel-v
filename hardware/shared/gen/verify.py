#!/usr/bin/env python3
"""Schematic gate, from KiCad's own ERC and netlist exports.

    python3 verify.py [--mutate]

check_nets() traces the circuit from the jacks and the header with the data sheet pin numbers below, without reading the
specification: it also runs on the pad nets of a board file. Every net it passes must hold exactly the listed terminals. The
netlist is then compared with the specification, and every part with the component inventory. --mutate breaks a copy once per
rule and requires the matching finding.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402

REPO = HERE.parents[2]
KICAD = '10.0.9'
INVENTORY = REPO / '.claude/skills/component-spec-audit/references/inventory.json'
FIELDS = ('MPN', 'Manufacturer', 'LCSC')
KINDS = {line[3]: kind for kind, line in spec.LINES.items()}

# Data sheet pins. Two-pin resistors, capacitors and fuses have no polarity and need no entry.
PINS = {
    'power': {**dict.fromkeys(('1', '2'), 'neg'), **dict.fromkeys('345678', 'gnd'), **dict.fromkeys(('9', '10'), 'pos')},  # Doepfer A-100 10-pin bus
    'opamp': {'1': 'out1', '2': 'in1-', '3': 'in1+', '7': 'out2', '6': 'in2-', '5': 'in2+', '8': 'out3', '9': 'in3-', '10': 'in3+',
              '14': 'out4', '13': 'in4-', '12': 'in4+', '4': 'v+', '11': 'v-'},                                            # OPA4197 D, TI SBOS737
    'dual': {'1': 'out1', '2': 'in1-', '3': 'in1+', '7': 'out2', '6': 'in2-', '5': 'in2+', '8': 'v+', '4': 'v-'},          # OPA2197 D, TI SBOS737
    'regulator': {'8': 'in', '1': 'out', **dict.fromkeys('2367', 'com'), **dict.fromkeys('45', 'nc')},                     # UA78L05 D, TI SLVS010
    'diodes': {'1': 'a', '2': 'k', '3': 'mid'},                                                                            # BAV99: anode 1, cathode 2, 3 common
    'schottky': {'1': 'k', '2': 'a'},                                                                                      # D_SMA footprint: pad 1 is the cathode band
    'small100k': {'1': 'ccw', '2': 'wiper', '3': 'cw', '4': 'tab', '5': 'tab'},                                            # RV09AF drawing
    'slider': {'1': 'low', '2': 'wiper', '3': 'high', 'L': 'free', 'E': 'lamp-k', 'B': 'lamp-a'},                          # PTL, page 4, Circuit: B (+), E (-), L dummy
    # 2MS3, catalogue of the maker: the lever points away from the contact that it closes. Terminal 1 is at the right of the panel.
    'toggle': {'1': 'lever-left', '2': 'common', '3': 'lever-right'},
    'jack': {'T': 'tip', 'TN': 'switch', 'S': 'sleeve'},
}
SAME = {'opamp': 'amp', 'dual': 'amp'}         # any section of any package may do any job
SECTIONS = '1234'


def kicad(*args) -> str:
    r = subprocess.run(['kicad-cli', *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'kicad-cli {" ".join(map(str, args))} failed: {r.stdout}{r.stderr}')
    return r.stdout.strip()


def read_netlist(path: Path):
    """({net name: set of (ref, pin)}, {ref: (MPN, manufacturer, LCSC code, footprint)})."""
    root = ET.parse(path).getroot()
    nets = {n.get('name'): {(x.get('ref'), x.get('pin')) for x in n.iter('node')} for n in root.iter('net')}
    parts = {c.get('ref'): (*(c.findtext(f'fields/field[@name="{f}"]') or '' for f in FIELDS), c.findtext('footprint').split(':')[-1])
             for c in root.iter('comp')}
    return nets, parts


class Trace:
    """Follows nets through parts, and collects findings instead of stopping.

    A terminal is written kind.pin, such as slider.low, or only the kind for a part without polarity. Op amp terminals are written
    amp.pin without the package and the section, because any section may do any job."""

    def __init__(self, nets, kinds):
        self.nets, self.kinds, self.errors = nets, kinds, []
        self.at = {node: name for name, nodes in nets.items() for node in nodes}

    def need(self, ok, message):
        if not ok:
            self.errors.append(message)
        return ok

    def terminal(self, node):
        ref, pin = node
        kind = self.kinds.get(ref, '?')
        return f'{SAME.get(kind, kind)}.{re.sub("[1-4]", "", PINS[kind].get(pin, pin))}' if kind in PINS else kind

    def pin(self, ref, name):
        """The net of a named pin."""
        return next((self.at.get((ref, p)) for p, n in PINS[self.kinds[ref]].items() if n == name), None)

    def holds(self, net, want, label):
        """The net has exactly these terminals, written as '2*kind.pin kind'."""
        expected = []
        for item in want.split():
            count, _, name = item.rpartition('*')
            expected += [name] * int(count or 1)
        have = sorted(map(self.terminal, self.nets.get(net, ())))
        self.need(have == sorted(expected), f'{label}: {net} holds {", ".join(have)}, expected {", ".join(sorted(expected))}')

    def across(self, net, kind, label):
        """Far net of the only unpolarized part of a kind on a net."""
        found = sorted({r for r, _ in self.nets.get(net, ()) if self.kinds.get(r) == kind})
        if not self.need(len(found) == 1, f'{label}: expected one {kind} on {net}, found {found}'):
            return None
        a, b = (self.at.get((found[0], p)) for p in '12')
        return b if a == net else a

    def between(self, a, b, kind, label):
        """At least one part of a kind joins two nets."""
        self.need(any(self.kinds.get(r) == kind and {self.at.get((r, '1')), self.at.get((r, '2'))} == {a, b} for r, _ in self.nets.get(a, ())),
                  f'{label}: no {kind} between {a} and {b}')

    def owner(self, net, terminal, label):
        """(reference, section) of the only such terminal on a net."""
        found = [(r, PINS[self.kinds[r]][p]) for r, p in self.nets.get(net, ()) if self.terminal((r, p)) == terminal]
        if not self.need(len(found) == 1, f'{label}: expected one {terminal} on {net}, found {len(found)}'):
            return None, ''
        ref, name = found[0]
        return ref, ''.join(c for c in name if c in SECTIONS)

    def amp(self, net, side, label):
        """(output net, net of the other input) of the amplifier that has one input on a net."""
        ref, n = self.owner(net, f'amp.in{side}', label)
        return (self.pin(ref, f'out{n}'), self.pin(ref, f'in{n}{"+" if side == "-" else "-"}')) if ref else (None, None)

    def loose(self, node):
        net = self.at.get(node)
        return net is None or (len(self.nets[net]) == 1 and net.startswith('unconnected-'))


def _power(t: Trace) -> None:
    gnd, vcc, vee, n5 = spec.GND, spec.VCC, spec.VEE, spec.N5V
    header = next((r for r, k in t.kinds.items() if k == 'power'), None)
    rail = {name: {t.at.get((header, p)) for p, n in PINS['power'].items() if n == name} for name in ('neg', 'gnd', 'pos')}
    t.need(rail['gnd'] == {gnd}, f'power header: ground pins are on {rail["gnd"]}')
    for name, supply, first, second in (('pos', vcc, 'a', 'k'), ('neg', vee, 'k', 'a')):
        label = f'{"+12" if name == "pos" else "-12"} V entry'
        if not t.need(len(rail[name]) == 1, f'{label}: header pins are on {rail[name]}'):
            continue
        raw = next(iter(rail[name]))
        t.holds(raw, f'2*power.{name} schottky.{first}', label)
        middle = t.pin(t.owner(raw, f'schottky.{first}', label)[0] or header, second)
        t.holds(middle, f'schottky.{second} fuse', label)
        t.need(t.across(middle, 'fuse', label) == supply, f'{label}: the fuse does not feed {supply}')
        for kind, want in (('100n', 4), ('10u', 1)):
            near = sum(1 for r in {r for r, _ in t.nets.get(supply, ())} if t.kinds[r] == kind and {t.at.get((r, p)) for p in '12'} == {supply, gnd})
            t.need(near == want, f'{supply} has {near} capacitors {kind} to GND, needs {want}')
    t.holds(vcc, 'fuse 10u 4*100n 4*amp.v+ 100R', 'VCC')
    t.holds(vee, 'fuse 10u 4*100n 4*amp.v-', 'VEE')

    ref = next((r for r, k in t.kinds.items() if k == 'regulator'), None)
    p5 = t.pin(ref, 'out')
    feed = t.across(vcc, '100R', '+5 V supply filter')
    t.holds(feed, '100R 1u regulator.in', '+5 V supply filter')
    t.between(feed, gnd, '1u', '+5 V supply filter')
    t.need(all(t.at.get((ref, p)) == gnd for p in '2367'), '+5 V: a common pin of the regulator is not on GND')
    t.need(all(t.loose((ref, p)) for p in '45'), '+5 V: a pin of the regulator that must stay open is connected')
    t.holds(p5, 'regulator.out 10u 51k', '+5 V loads')
    t.between(p5, gnd, '10u', '+5 V output capacitor')
    t.holds(n5, 'amp.out 51k 22p 3*slider.high', '-5 V loads')
    node = t.across(p5, '51k', '-5 V inverter')
    t.holds(node, '2*51k 22p amp.in-', '-5 V inverter')
    t.need(t.amp(node, '-', '-5 V inverter') == (n5, gnd), '-5 V inverter: not an inverter of +5 V')
    t.between(node, n5, '51k', '-5 V inverter')
    t.between(node, n5, '22p', '-5 V inverter')


def _attenuverter(t: Trace, name: str, tip: str | None, knob: dict, jack_end: str, load: str) -> str | None:
    """One pot between a jack and GND, and one op amp. Returns its output net. jack_end is the end of the pot at the jack: with cw, clockwise is +1."""
    label = f'ATTEN {name}'
    other = 'cw' if jack_end == 'ccw' else 'ccw'
    t.holds(tip, f'jack.tip 100k 22p small100k.{jack_end}', f'{label} jack')
    t.need((knob[jack_end], knob[other]) == (tip, spec.GND), f'{label} pot: the clockwise end must be {"at the jack" if jack_end == "cw" else "on GND"}')
    sense = t.across(tip, '100k', label)
    t.holds(sense, '2*100k 2*22p amp.in-', label)
    t.between(tip, sense, '22p', f'{label}, capacitor across the input resistor')
    out, plus = t.amp(sense, '-', label)
    t.between(sense, out, '100k', f'{label} feedback')
    t.between(sense, out, '22p', f'{label} feedback')
    t.holds(plus, '10k amp.in+', label)
    t.holds(knob['wiper'], '10k small100k.wiper', label)
    t.between(plus, knob['wiper'], '10k', label)
    t.holds(out, f'amp.out 100k 22p {load}', label)
    return out


def _channel(t: Trace, n: int, tip: dict, pot: dict, contact: str) -> str | None:
    """IN to OUT of one channel. Returns the net of its voltage in front of the output resistor. contact is the switch terminal that it feeds."""
    label = f'channel {n} sum'
    scaled = _attenuverter(t, str(n), tip[f'IN {n}'], pot[f'ATTEN {n}'], 'ccw', '100k')
    wiper = pot[f'V {n}']['wiper']
    t.holds(wiper, 'slider.wiper 100k', f'V {n} slider')
    node = t.across(wiper, '100k', label)
    t.holds(node, '3*100k 22p amp.in-', label)
    t.between(scaled, node, '100k', f'{label}: signal')
    volts, plus = t.amp(node, '-', label)
    t.need(plus == spec.GND, f'{label}: the non-inverting input is on {plus}')
    t.between(node, volts, '100k', f'{label} feedback')
    t.between(node, volts, '22p', f'{label} feedback')
    # Exact contents: switch and lamp take the signal in front of the output resistor, and nothing of OFFSET can reach it.
    t.holds(volts, f'amp.out 100k 22p 1.5k-out amp.in+ {contact}', f'V{n}, in front of OUT {n}')
    t.holds(tip[f'OUT {n}'], 'jack.tip 1.5k-out', f'OUT {n} jack')
    t.between(volts, tip[f'OUT {n}'], '1.5k-out', f'OUT {n} jack')
    return volts


def _main(t: Trace, volts: dict, tip: dict, pot: dict) -> None:
    toggle = next(r for r, k in t.kinds.items() if k == 'toggle')
    common = t.pin(toggle, 'common')
    t.need((t.pin(toggle, 'lever-left'), t.pin(toggle, 'lever-right')) == (volts[1], volts[3]), 'switch: lever left is not channel 1, or lever right is not channel 3')
    t.holds(common, 'toggle.common 4.7k amp.in+', 'common contact')
    t.between(common, volts[2], '4.7k', 'switch, middle position: channel 2')
    chosen, minus = t.amp(common, '+', 'switch buffer')
    t.need(minus == chosen, f'switch buffer: its inverting input is on {minus}, not on its output')
    t.holds(chosen, 'amp.out amp.in- 10k-exact', 'switch buffer')
    offset = _attenuverter(t, 'OFFSET', tip['OFFSET'], pot['ATTEN OFFSET'], 'cw', '10k-exact')
    plus = t.across(chosen, '10k-exact', 'MAIN sum')
    t.holds(plus, '2*10k-exact amp.in+', 'MAIN sum')
    t.between(plus, offset, '10k-exact', 'MAIN sum: OFFSET')
    total, minus = t.amp(plus, '+', 'MAIN sum')
    t.holds(minus, '2*10k-exact 22p amp.in-', 'MAIN sum')
    t.between(minus, spec.GND, '10k-exact', 'MAIN sum: gain 2')
    t.between(minus, total, '10k-exact', 'MAIN sum: gain 2')
    t.between(minus, total, '22p', 'MAIN sum')
    t.holds(total, 'amp.out 10k-exact 22p amp.in+', 'MAIN sum')
    drive, sense = t.amp(total, '+', 'MAIN output')
    t.holds(sense, '100k 1n amp.in-', 'MAIN output')
    t.between(sense, tip['MAIN'], '100k', 'MAIN output: the feedback must come from the jack')
    t.between(sense, drive, '1n', 'MAIN output: fast feedback')
    t.holds(drive, 'amp.out 1n 1.5k-out', 'MAIN output')
    t.holds(tip['MAIN'], 'jack.tip 1.5k-out 100k', 'MAIN jack')
    t.between(drive, tip['MAIN'], '1.5k-out', 'MAIN jack')


def _lamp(t: Trace, n: int, knob: dict, source: str | None) -> None:
    """The slider's lamp in the feedback of a follower, its current set by 2.2k, one diode the other way round."""
    label, low, high = f'V {n} lamp', knob['lamp-k'], knob['lamp-a']
    t.holds(low, 'slider.lamp-k amp.in- 2.2k diodes.a', label)
    t.between(low, spec.GND, '2.2k', label)
    t.holds(high, 'slider.lamp-a amp.out diodes.mid', label)
    t.need(t.amp(low, '-', label) == (high, source), f'{label}: its amplifier does not follow V{n}')
    back, _ = t.owner(high, 'diodes.mid', label)
    t.need(back and t.at.get((back, '1')) == low and t.loose((back, '2')), f'{label}: the diode does not run against the lamp')


def check_nets(board: str, nets: dict[str, set], kinds: dict[str, str] | None = None) -> list[str]:
    """Findings of the circuit rules on {net name: {(ref, pin)}}, from a schematic or from board pads."""
    kinds = kinds or {ref: KINDS[p['MPN']] for ref, p in spec.placed(board).items()}
    t = Trace(nets, kinds)
    gnd = spec.GND
    _power(t)

    tip = {}
    for ref, (name, _) in spec.JACKS.items():
        tip[name] = t.at.get((ref, 'T'))
        t.need(t.at.get((ref, 'S')) == gnd, f'{name} jack: sleeve is on {t.at.get((ref, "S"))}')
        if name.startswith('OUT') or name == 'MAIN':
            t.need(t.loose((ref, 'TN')), f'{name} jack: switch contact is on {t.at.get((ref, "TN"))}')
        else:
            t.need(t.at.get((ref, 'TN')) == gnd, f'{name} jack: switch contact is on {t.at.get((ref, "TN"))}, not GND')
    pot = {}
    for ref, (name, *_) in spec.POTS.items():
        if kinds.get(ref) == 'slider':
            pot[name] = {n: t.pin(ref, n) for n in ('low', 'wiper', 'high', 'lamp-a', 'lamp-k')}
            t.need(t.loose((ref, 'L')), f'{name} slider: the dummy pin L is connected')
            t.need((pot[name]['low'], pot[name]['high']) == (gnd, spec.N5V), f'{name} slider: down is not GND, or up is not -5 V')
        else:
            pot[name] = {n: t.pin(ref, n) for n in ('ccw', 'wiper', 'cw')}
            t.need(all(t.at.get((ref, p)) == gnd for p in '45'), f'{name} pot: a mounting tab is not on GND')

    volts = {n: _channel(t, n, tip, pot, contact) for n, contact in ((1, 'toggle.lever-left'), (2, '4.7k'), (3, 'toggle.lever-right'))}
    _main(t, volts, tip, pot)
    for n in volts:
        _lamp(t, n, pot[f'V {n}'], volts[n])
    outputs = {t.at.get((r, p)) for r, k in kinds.items() if k in SAME for p, name in PINS[k].items() if name.startswith('out')}
    t.need(len(outputs) == 14 and not any(t.loose((r, p)) for r, k in kinds.items() if k in SAME for p in PINS[k]), f'op amps: {len(outputs)} of 14 have a job')
    return [f'{board}: {e}' for e in t.errors]


def inventory(board: str) -> dict[str, tuple]:
    out = {}
    for line in json.loads(INVENTORY.read_text())['lines']:
        out |= {p['refdes']: (line['mpn'], line['manufacturer'], line['lcsc']) for p in line['placements'] if p['board'] == board and not p['dnp']}
    return out


def check(root: Path, board: str, erc=True) -> list[str]:
    sch = root / spec.FOLDER[board] / 'cad' / f'{board}.kicad_sch'
    errors = []
    with tempfile.TemporaryDirectory() as d:
        if erc:
            kicad('sch', 'erc', '--severity-all', '--format', 'json', '-o', f'{d}/erc.json', sch)
            report = json.loads(Path(f'{d}/erc.json').read_text())
            errors += [f'{board}: ERC {v["type"]}: {v["description"]}' for s in report['sheets'] for v in s['violations']]
        kicad('sch', 'export', 'netlist', '--format', 'kicadxml', '-o', f'{d}/net.xml', sch)
        nets, parts = read_netlist(Path(f'{d}/net.xml'))
    unknown = {r: p[0] for r, p in parts.items() if p[0] not in KINDS}
    if unknown:
        return errors + [f'{board}: unknown parts {unknown}']
    errors += check_nets(board, nets, {r: KINDS[p[0]] for r, p in parts.items()})
    at = {node: name for name, nodes in nets.items() for node in nodes}
    for pin, want in spec.nets(board).items():
        have = at.pop(pin, None)
        if have != want and not (want is None and (have or '').startswith('unconnected-')):
            errors.append(f'{board}: {pin} is on {have}, the specification says {want}')
    errors += [f'{board}: unexpected pin {pin}' for pin in at]
    if (want := {r: (p['MPN'], p['Manufacturer'], p['LCSC'], p['footprint']) for r, p in spec.placed(board).items()}) != parts:
        errors.append(f'{board}: parts differ from the specification: {sorted(set(parts.items()) ^ set(want.items()))}')
    if (listed := inventory(board)) != (have := {r: p[:3] for r, p in parts.items()}):
        errors.append(f'{board}: parts differ from the inventory: {sorted(set(have.items()) ^ set(listed.items()))}')
    return errors


def netlist(board: str) -> dict[str, set]:
    out: dict[str, set] = {}
    for pin, net in spec.nets(board).items():
        out.setdefault(net or f'unconnected-({pin[0]}-{pin[1]})', set()).add(pin)
    return out


def move(*steps):
    """Mutation: put pins on other nets. Pins are written U1.3; a target is a pin or a net name."""
    def change(nets):
        for pin, target in steps:
            node, goal = tuple(pin.split('.')), tuple(target.split('.'))
            net = next(k for k, v in nets.items() if goal in v or spec.plain(k) == target)
            for nodes in nets.values():
                nodes.discard(node)
            nets[net].add(node)
    return change


def swap(a, b):
    """Mutation: exchange two pins."""
    def change(nets):
        one, two = tuple(a.split('.')), tuple(b.split('.'))
        x, y = (next(k for k, v in nets.items() if n in v) for n in (one, two))
        nets[x].remove(one), nets[y].remove(two), nets[x].add(two), nets[y].add(one)
    return change


# rule: (expected finding, change to the netlist)
MUTATIONS = {
    'a reversed Schottky on +12 V': (r'\+12 V entry', swap('D1.1', 'D1.2')),
    'a reversed Schottky on -12 V': (r'-12 V entry', swap('D2.1', 'D2.2')),
    'a header turned round': (r'power header|V entry: header pins', move(('P1.1', 'D1.2'), ('P1.9', 'D2.1'))),
    'a header ground pin on a rail': (r'power header: ground pins', move(('P1.3', 'P1.1'))),
    'swapped op amp supplies': (r'VCC holds', swap('U1.4', 'U1.11')),
    'swapped dual op amp supplies': (r'VCC holds', swap('U4.8', 'U4.4')),
    'a missing decoupling capacitor': (r'VEE has 3 capacitors 100n', move(('C205.2', 'GND'))),
    'a missing bulk capacitor': (r'VCC has 0 capacitors 10u', move(('C1.1', 'GND'))),
    'swapped regulator pins': (r'\+5 V', swap('U5.8', 'U5.1')),
    'a regulator pin off ground': (r'common pin of the regulator', move(('U5.6', 'VEE'))),
    'a connected open pin of the regulator': (r'must stay open', move(('U5.4', 'GND'))),
    'a regulator without its supply filter': (r'\+5 V supply filter|VCC holds', move(('U5.8', 'VCC'))),
    'swapped inputs of the -5 V inverter': (r'-5 V inverter', swap('U1.13', 'U1.12')),
    'an extra load on -5 V': (r'-5 V loads', move(('R401.2', '-5V'))),
    'a reversed V 1 slider': (r'V 1 slider: down', swap('RV1.1', 'RV1.3')),
    'a reversed V 2 slider': (r'V 2 slider: down', swap('RV2.1', 'RV2.3')),
    'a reversed V 3 slider': (r'V 3 slider: down', swap('RV3.1', 'RV3.3')),
    'a slider on +5 V': (r'V 1 slider: down', move(('RV1.3', '+5V'))),
    'a reversed ATTEN 1 pot': (r'ATTEN 1 pot: the clockwise end must be on GND', swap('RV4.1', 'RV4.3')),
    'a reversed ATTEN 2 pot': (r'ATTEN 2 pot: the clockwise end must be on GND', swap('RV5.1', 'RV5.3')),
    'a reversed ATTEN 3 pot': (r'ATTEN 3 pot: the clockwise end must be on GND', swap('RV6.1', 'RV6.3')),
    'a reversed ATTEN OFFSET pot': (r'ATTEN OFFSET pot: the clockwise end must be at the jack', swap('RV7.1', 'RV7.3')),
    'a pot tab off ground': (r'ATTEN 2 pot: a mounting tab', move(('RV5.4', 'IN2'))),
    'swapped inputs of an attenuverter': (r'ATTEN 1', swap('U1.2', 'U1.3')),
    'an attenuverter without its second capacitor': (r'ATTEN 1', move(('C101.1', 'GND'))),
    'an OFFSET attenuverter without its second capacitor': (r'ATTEN OFFSET', move(('C401.1', 'GND'))),
    'an attenuverter without its feedback capacitor': (r'ATTEN 3', move(('C302.1', 'GND'))),
    'crossed channels': (r'channel [12] sum', swap('R104.1', 'R204.1')),
    'swapped inputs of a channel sum': (r'channel 2 sum', swap('U2.6', 'U2.5')),
    'a slider on another channel': (r'channel 1 sum|V 1 slider', swap('R105.1', 'R205.1')),
    'an OUT without its resistor': (r'OUT 3', move(('J6.T', 'V3'))),
    'crossed outputs': (r'OUT 1 jack', swap('J4.T', 'J5.T')),
    'a switch that takes OUT 1 behind its resistor': (r'V1, in front of OUT 1|OUT 1 jack', move(('SW1.1', 'OUT1'))),
    'a middle position that takes OUT 2 behind its resistor': (r'V2, in front of OUT 2|OUT 2 jack', move(('R401.1', 'OUT2'))),
    'switch positions 1 and 3 exchanged': (r'switch: lever left', swap('SW1.1', 'SW1.3')),
    'the common contact at the side': (r'common contact|switch: lever left', swap('SW1.2', 'SW1.1')),
    'channel 2 straight on the common contact': (r'common contact', move(('R401.1', 'COM'), ('SW1.2', 'V2'))),
    'channel 2 on an outer contact': (r'switch: lever left|V2, in front', swap('R401.1', 'SW1.3')),
    'swapped inputs of the switch buffer': (r'switch buffer|common contact', swap('U4.2', 'U4.3')),
    'OFFSET into channel 1': (r'V1, in front|channel 1 sum|ATTEN OFFSET', move(('R406.1', 'SUM1'))),
    'OFFSET in front of the switch buffer': (r'common contact', move(('R406.2', 'COM'))),
    'swapped inputs of the MAIN sum': (r'MAIN sum', swap('U4.5', 'U4.6')),
    'a MAIN sum without gain 2': (r'MAIN sum', move(('R407.2', 'MIX'))),
    'MAIN feedback from the op amp instead of the jack': (r'MAIN output|MAIN jack', move(('R410.1', 'MAIN_D'))),
    'MAIN without its fast feedback': (r'MAIN output', move(('C404.2', 'GND'))),
    'swapped inputs of the MAIN output': (r'MAIN output|MAIN sum', swap('U3.13', 'U3.12')),
    'a MAIN jack without its resistor': (r'MAIN', move(('J7.T', 'MAIN_D'))),
    'a reversed lamp': (r'V 1 lamp', swap('RV1.B', 'RV1.E')),
    'a reversed lamp diode': (r'V 2 lamp', swap('D502.1', 'D502.2')),
    'a lamp without its current resistor': (r'V 3 lamp', move(('R503.2', 'VEE'))),
    'swapped inputs of a lamp driver': (r'V 2 lamp', swap('U2.9', 'U2.10')),
    'a lamp on another channel': (r'lamp: its amplifier', swap('U1.10', 'U2.10')),
    'the dummy pin L of a slider on ground': (r'dummy pin L', move(('RV3.L', 'GND'))),
    'a lamp on the dummy pin L': (r'dummy pin L', swap('RV3.B', 'RV3.L')),
    'two op amp outputs joined': (r'op amps: 13', move(('U3.8', 'U3.7'))),
    'a sleeve off ground': (r'IN 3 jack: sleeve', move(('J3.S', 'J3.T'))),
    'an open switch contact at an input': (r'OFFSET jack: switch contact', move(('J8.TN', 'NOWHERE'))),
    'a switch contact of an output on ground': (r'MAIN jack: switch contact', move(('J7.TN', 'GND'))),
}


def mutate() -> int:
    clean = netlist(spec.BOARD) | {'NOWHERE': set()}
    if found := check_nets(spec.BOARD, clean):
        print('FAIL the clean netlist has findings', found)
        return 1
    failed = 0
    for label, (pattern, change) in MUTATIONS.items():
        nets = {k: set(v) for k, v in clean.items()}
        change(nets)
        errors = check_nets(spec.BOARD, nets)
        found = [e for e in errors if re.search(pattern, e)]
        failed += not found
        print(f'PASS rejects {label}: {found[0][:170]}' if found else f'FAIL accepts {label}: {errors}')
    # The same rules on edited schematic files, to prove that the KiCad export path reaches them.
    files = {
        'a schematic with an open net': (r'channel 1 sum', 'channels', '(label "SUM1"', '(label "OPEN"'),
        'a schematic with another resistor': (r'differ from the inventory', 'channels', '"RC1206FR-7W1K5L"', '"RC0603FR-0710KL"'),
    }
    for label, (pattern, sheet, old, new) in files.items():
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(REPO / 'hardware', Path(d) / 'hardware', ignore=shutil.ignore_patterns('fab', 'assembly', 'drawings', '*.glb'))
            path = Path(d) / spec.FOLDER[spec.BOARD] / f'cad/{sheet}.kicad_sch'
            text = path.read_text()
            assert old in text, (sheet, old)
            path.write_text(text.replace(old, new, 1))
            found = [e for e in check(Path(d), spec.BOARD, erc=False) if re.search(pattern, e)]
        failed += not found
        print(f'PASS rejects {label}: {found[0][:170]}' if found else f'FAIL accepts {label}')
    return int(failed > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--mutate', action='store_true')
    options = parser.parse_args()
    if (version := kicad('version')) != KICAD:
        raise SystemExit(f'requires KiCad {KICAD}, found {version}')
    errors = [e for board in spec.BOARDS for e in check(REPO, board)]
    for e in errors:
        print('FAIL', e)
    if errors:
        return 1
    print('PASS schematics: ERC empty, circuit rules, specification and inventory agree')
    return mutate() if options.mutate else 0


if __name__ == '__main__':
    raise SystemExit(main())
