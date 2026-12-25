"""The circuit: the only maintained electrical source.

Blocks that another module can copy are functions of their own: attenuverter() is a bipolar knob that is fit for audio, selector() chooses one of
three signals with a plain on-off-on toggle, exact_output() drives a jack that is exact there and stable with a cable. Every pin of every part is
listed; None is a deliberate no-connect. Orderable identities live here once; the evidence for them is in the component owner bundles.
"""
from __future__ import annotations

from core import Part, Sheet

LIB = 'tzdm-sel-v'
BOARD = 'tzdm-sel-v-3u'
FOLDER = {BOARD: f'hardware/{BOARD}'}
GND, VCC, VEE, P5V, N5V = 'GND', 'VCC', 'VEE', '+5V', '-5V'

R0603, R1206, C0603, C1206 = 'R_0603_1608Metric', 'R_1206_3216Metric', 'C_0603_1608Metric', 'C_1206_3216Metric'
JACK_FP = 'Jack_3.5mm_HOAUC_PJ301CM'
SMALL_FP = 'Potentiometer_Alpha_RV09AF-40'                  # the small potentiometer: its knurled shaft is the knob
SLIDER_FP = 'Slider_Bourns_PTL30'
TOGGLE_FP = 'Toggle_Dailywell_2MS_T1B1M1'
QUAD_FP = 'SOIC-14_3.9x8.7mm_P1.27mm'
POT_FPS = (SMALL_FP,)
POWER_FP = 'IDC-Header_2x05_XUNPU_Vertical'

# Parts that stand on the front of the board. Everything else stands on the rear.
FRONT_FP = {JACK_FP, SLIDER_FP, TOGGLE_FP, *POT_FPS}
THROUGH_FP = FRONT_FP | {POWER_FP}


def _r(value, mpn, lcsc, fp=R0603):
    return ('R', value, fp, mpn, 'YAGEO', lcsc)


# kind: (symbol, value, footprint, MPN, manufacturer, LCSC code; empty = none adopted)
LINES = {
    'jack': ('PJ301CM', 'PJ301CM', JACK_FP, 'HYCW-PJ301CM-146B', 'HOAUC', 'C56407603'),
    'slider': ('PTL30', '10k linear, red lamp', SLIDER_FP, 'PTL30-10R0-103B2', 'Bourns', 'C17590043'),
    'small100k': ('RV09AF', '100k linear, centre click', SMALL_FP, 'RV09AF-40-25K-B100K-0C85', 'Alpha', ''),
    'toggle': ('Toggle_SPDT', 'on-off-on', TOGGLE_FP, '2MS3T1B1M1QES-5', 'Dailywell', 'C908281'),
    'power': ('Conn_02x05_Odd_Even', 'IDC2.54-01-05PZS', POWER_FP, 'IDC2.54-01-05PZS', 'XUNPU', 'C7501626'),
    'opamp': ('OPA4197IDR', 'OPA4197IDR', QUAD_FP, 'OPA4197IDR', 'Texas Instruments', 'C2058532'),
    'dual': ('OPA2197IDR', 'OPA2197IDR', 'SOIC-8_3.9x4.9mm_P1.27mm', 'OPA2197IDR', 'Texas Instruments', 'C139363'),
    'regulator': ('UA78L05ACDR', 'UA78L05ACDR', 'SOIC-8_3.9x4.9mm_P1.27mm', 'UA78L05ACDR', 'Texas Instruments', 'C87360'),
    'diodes': ('BAV99', 'BAV99,215', 'SOT-23', 'BAV99,215', 'Nexperia', 'C2500'),
    'schottky': ('D_Schottky', 'SS14', 'D_SMA', 'SS14-E3/61T', 'Vishay', 'C47460'),
    'fuse': ('Polyfuse', '160mA 30V PTC', R1206, '1206L016WR', 'Littelfuse', 'C151161'),
    '100R': _r('100 1%', 'RC0603FR-07100RL', 'C105588'), '2.2k': _r('2.2k 1%', 'RC0603FR-072K2L', 'C114662'),
    '4.7k': _r('4.7k 1%', 'RC0603FR-074K7L', 'C99782'), '10k': _r('10k 1%', 'RC0603FR-0710KL', 'C98220'),
    '10k-exact': _r('10k 0.1%', 'RT0603BRD0710KL', 'C95204'), '51k': _r('51k 0.1%', 'RT0603BRD0751KL', 'C861458'),
    '100k': _r('100k 0.1%', 'RT0603BRD07100KL', 'C122538'), '1.5k-out': _r('1.5k 1% 0.5W', 'RC1206FR-7W1K5L', 'C4049550', R1206),
    '22p': ('C', '22p 50V C0G', C0603, 'CC0603JRNPO9BN220', 'YAGEO', 'C105620'),
    '1n': ('C', '1n 50V C0G', C0603, 'CL10C102JB8NNNC', 'Samsung Electro-Mechanics', 'C163508'),
    '100n': ('C', '100n 50V X7R', C0603, 'CC0603KRX7R9BB104', 'YAGEO', 'C14663'),
    '1u': ('C', '1u 50V X5R', C0603, 'CL10A105KB8NNNC', 'Samsung Electro-Mechanics', 'C15849'),
    '10u': ('C', '10u 50V X5R', C1206, 'CL31A106KBHNNNE', 'Samsung Electro-Mechanics', 'C13585'),
}

CHANNELS = (1, 2, 3)
# Panel: reference: (name, net of the tip); inputs have their switch contact on GND, so an unpatched input reads 0 V.
JACKS = {**{f'J{n}': (f'IN {n}', f'IN{n}') for n in CHANNELS}, **{f'J{n + 3}': (f'OUT {n}', f'OUT{n}') for n in CHANNELS},
         'J7': ('MAIN', 'MAIN'), 'J8': ('OFFSET', 'OFFSET')}
OUTPUTS = ('J4', 'J5', 'J6', 'J7')
INPUTS = tuple(j for j in JACKS if j not in OUTPUTS)
# reference: (name, kind, counter-clockwise or lower end, wiper, clockwise or upper end)
# The sum of a channel inverts and the sum of MAIN does not, so the ATTEN knobs of the channels have their clockwise end at GND and that of OFFSET at its jack.
POTS = {**{f'RV{n}': (f'V {n}', 'slider', GND, f'S{n}', N5V) for n in CHANNELS},
        **{f'RV{n + 3}': (f'ATTEN {n}', 'small100k', f'IN{n}', f'W{n}', GND) for n in CHANNELS},
        'RV7': ('ATTEN OFFSET', 'small100k', GND, 'WO', 'OFFSET')}
# Lamp in the lever of a slider: (anode, cathode). Bourns PTL data sheet, page 4, Circuit: B is plus, E is minus, L is a dummy terminal.
LAMPS = {f'RV{n}': (f'L{n}_B', f'L{n}_E') for n in CHANNELS}
# reference: (name, contact 1, common 2, contact 3). Seen from the front, terminal 1 is at the right and 3 at the left. In the maker's table the
# lever points away from the contact that it closes: left closes 1, right closes 3, and the middle closes nothing.
TOGGLES = {'SW1': ('channel for MAIN', 'V1', 'COM', 'V3')}

# OPA4197 SOIC-14 sections: (output, inverting, non-inverting); section 5 is the supply pair 4 and 11.
QUAD = {1: ('1', '2', '3'), 2: ('7', '6', '5'), 3: ('8', '9', '10'), 4: ('14', '13', '12')}
# OPA2197 SOIC-8 sections, in the same order; section 3 is the supply pair 8 and 4.
DUAL = {1: ('1', '2', '3'), 2: ('7', '6', '5')}

# Op amp of every job: a quad for each channel, and the dual beside the toggle. No amplifier is left over.
AMPS = {**{f'A{n}': (f'U{n}', 1) for n in CHANNELS}, **{f'V{n}': (f'U{n}', 2) for n in CHANNELS}, **{f'L{n}_B': (f'U{n}', 3) for n in CHANNELS},
        N5V: ('U1', 4), 'AO': ('U2', 4), 'MAIN_D': ('U3', 4), 'BUF': ('U4', 1), 'MIX': ('U4', 2)}


class _Builder:
    """Collects the parts of one sheet on a grid and numbers resistors, capacitors and diodes from a base."""

    def __init__(self, base: int):
        self.parts, self.spot = [], 0
        self.start(base)

    def start(self, base: int):
        """Count from another base from here on, so that every channel numbers its parts the same way."""
        self.base, self.count = base, {}

    def _place(self):
        column, row = self.spot % 10, self.spot // 10
        self.spot += 1
        return round(38.1 + 55.88 * column, 4), round(43.18 + 50.8 * row, 4)

    def add(self, kind, pins, role, ref=None, unit=1):
        symbol, value, fp, mpn, maker, lcsc = LINES[kind]
        if ref is None:
            prefix = {'R': 'R', 'C': 'C', 'Polyfuse': 'F'}.get(symbol, 'D')
            self.count[prefix] = self.count.get(prefix, 0) + 1
            ref = f'{prefix}{self.base + self.count[prefix]}'
        if not isinstance(pins, dict):
            pins = {str(n): net for n, net in enumerate(pins, 1)}
        self.parts.append(Part(symbol, ref, *self._place(), pins, value, f'{LIB}:{fp}', {'MPN': mpn, 'Manufacturer': maker, 'LCSC': lcsc, 'Role': role}, unit))
        return ref

    def amp(self, out, minus, plus, role):
        """The op amp that AMPS names for this output net."""
        ref, unit = AMPS[out]
        dual = ref == 'U4'
        self.add('dual' if dual else 'opamp', dict(zip((DUAL if dual else QUAD)[unit], (out, minus, plus))), role, ref, unit)

    def supply(self, kind, ref, unit, pins, more=None):
        """Supply pins of a chip with a 100 nF capacitor at each."""
        self.add(kind, dict(zip(pins, (VCC, VEE))) | (more or {}), 'supply pins', ref, unit)
        self.add('100n', (VCC, GND), f'{ref} VCC decoupling')
        self.add('100n', (GND, VEE), f'{ref} VEE decoupling')

    def panel(self, *refs):
        for ref in refs:
            if ref in JACKS:
                name, net = JACKS[ref]
                self.add('jack', {'T': net, 'S': GND, 'TN': GND if ref in INPUTS else None}, name, ref)
            elif ref in TOGGLES:
                name, *contacts = TOGGLES[ref]
                self.add('toggle', contacts, name, ref)
            else:
                name, kind, low, wiper, high = POTS[ref]
                rest = {'B': LAMPS[ref][0], 'E': LAMPS[ref][1], 'L': None} if ref in LAMPS else {'4': GND, '5': GND}
                self.add(kind, {'1': low, '2': wiper, '3': high, **rest}, name, ref)

    def lamp(self, slider, source, foot=GND):
        """Current through the lamp of a slider: the voltage from foot to source over 2.2k. The diode carries the current while that voltage
        is negative, so the lamp stays dark, sees no reverse voltage, and the amplifier keeps its loop closed. Taken from tzdm-fold."""
        anode, cathode = LAMPS[slider]
        name = POTS[slider][0]
        self.amp(anode, cathode, source, f'{name} lamp driver')
        self.add('2.2k', (cathode, foot), f'{name} lamp current')
        self.add('diodes', (cathode, None, anode), f'{name} lamp: carries the current of negative voltages; second diode unused')

    def flags(self, *nets):
        for net in nets:
            self.parts.append(Part('PWR_FLAG', f'#FLG{self.base + len(self.parts)}', *self._place(), {'1': net}, 'PWR_FLAG', flag=True))

    def sheet(self, name, title):
        return Sheet(name, title, tuple(self.parts))


# --- blocks for other modules -------------------------------------------------------------------------------------------------------

def attenuverter(b: _Builder, source: str, wiper: str, out: str, name: str) -> None:
    """out = (2 w - 1) times source, where w is the travel of the 100 k pot from GND to source. Also in tzdm-mix4 and tzdm-vcf, for slow CVs.

    The 22 pF across the input resistor is new. It delays the inverting half as much as the 22 pF of the feedback does, so that audio cancels
    with the knob in the middle."""
    b.add('100k', (source, f'{out}_FB'), f'{name} input')
    b.add('22p', (source, f'{out}_FB'), f'{name}: cancels audio with the knob in the middle')
    b.add('100k', (out, f'{out}_FB'), f'{name} feedback')
    b.add('22p', (out, f'{out}_FB'), f'{name} compensation')
    b.add('10k', (wiper, f'{out}_P'), f'{name} input protection')
    b.amp(out, f'{out}_FB', f'{out}_P', name)


def selector(b: _Builder, toggle: str, middle: str, out: str) -> None:
    """A follower of one of three op amp outputs. The outer contacts of an on-off-on toggle go straight to the common contact. The middle signal
    reaches it through 4.7 k and is heard when the toggle closes nothing; a closed contact overrides it. A larger resistor lets more of the open
    contacts through."""
    b.panel(toggle)
    common = TOGGLES[toggle][2]
    b.add('4.7k', (middle, common), 'middle position of the toggle')
    b.amp(out, out, common, 'follower of the common contact')


def exact_output(b: _Builder, source: str, jack: str, drive: str) -> None:
    """A follower whose slow feedback comes from the jack and whose fast feedback comes from the op amp.

    The jack is exact into any load. The step response depends on two times: 1.5 k with the cable and 100 k with 1 nF. The second is more than
    six times the first with 10 nF of cable, which keeps the overshoot small. tzdm-b-mult has the same cell with 1 k and 10 k."""
    b.amp(drive, f'{jack}_FB', source, f'{jack} output')
    b.add('1n', (drive, f'{jack}_FB'), f'{jack}: fast feedback, keeps the loop stable with a cable')
    b.add('1.5k-out', (drive, jack), f'{jack} short protection, inside the loop')
    b.add('100k', (jack, f'{jack}_FB'), f'{jack}: feedback from the jack')


# --- sheets -------------------------------------------------------------------------------------------------------------------------

def _channels() -> Sheet:
    b = _Builder(100)
    for n in CHANNELS:
        b.start(100 * n)
        b.panel(f'J{n}', f'RV{n + 3}', f'RV{n}', f'J{n + 3}')
        attenuverter(b, f'IN{n}', f'W{n}', f'A{n}', f'ATTEN {n}')
        b.add('100k', (f'A{n}', f'SUM{n}'), f'channel {n} sum: signal')
        b.add('100k', (f'S{n}', f'SUM{n}'), f'channel {n} sum: slider, 0 to -5 V')
        b.add('100k', (f'V{n}', f'SUM{n}'), f'channel {n} sum: feedback')
        b.add('22p', (f'V{n}', f'SUM{n}'), f'channel {n} sum compensation')
        b.amp(f'V{n}', f'SUM{n}', GND, f'channel {n} sum, inverts back')
        b.add('1.5k-out', (f'V{n}', f'OUT{n}'), f'OUT {n} short protection')
        b.supply('opamp', f'U{n}', 5, ('4', '11'))
    return b.sheet('channels', 'Three channels: attenuverter, slider V and OUT')


def _main() -> Sheet:
    b = _Builder(400)
    selector(b, 'SW1', 'V2', 'BUF')
    b.panel('J8', 'RV7')
    attenuverter(b, 'OFFSET', 'WO', 'AO', 'ATTEN OFFSET')
    b.add('10k-exact', ('BUF', 'MIX_P'), 'MAIN sum: chosen channel')
    b.add('10k-exact', ('AO', 'MIX_P'), 'MAIN sum: OFFSET')
    b.add('10k-exact', ('MIX_FB', GND), 'MAIN sum: gain 2')
    b.add('10k-exact', ('MIX', 'MIX_FB'), 'MAIN sum: gain 2')
    b.add('22p', ('MIX', 'MIX_FB'), 'MAIN sum compensation')
    b.amp('MIX', 'MIX_FB', 'MIX_P', 'MAIN sum, does not invert')
    exact_output(b, 'MIX', 'MAIN', 'MAIN_D')
    b.panel('J7')
    b.supply('dual', 'U4', 3, ('8', '4'))
    return b.sheet('main', 'Switch, OFFSET and MAIN')


def _lamps() -> Sheet:
    b = _Builder(500)
    for n in CHANNELS:
        b.lamp(f'RV{n}', f'V{n}')
    return b.sheet('lamps', 'Lamps in the sliders: the voltage of each channel')


def _power() -> Sheet:
    b = _Builder(0)
    b.add('power', ('NEG_RAW',) * 2 + (GND,) * 6 + ('POS_RAW',) * 2, 'Eurorack 10-pin: 1-2 -12 V (red stripe), 3-8 GND, 9-10 +12 V', 'P1')
    b.add('schottky', ('POS_D', 'POS_RAW'), '+12 V reverse polarity')
    b.add('fuse', ('POS_D', VCC), '+12 V resettable fuse')
    b.add('10u', (VCC, GND), 'VCC bulk')
    b.add('schottky', ('NEG_RAW', 'NEG_D'), '-12 V reverse polarity')
    b.add('fuse', ('NEG_D', VEE), '-12 V resettable fuse')
    b.add('10u', (GND, VEE), 'VEE bulk')
    b.add('100R', (VCC, 'REG_IN'), '+5 V supply filter')
    b.add('1u', ('REG_IN', GND), 'regulator input')
    b.add('regulator', {'8': 'REG_IN', **{p: GND for p in '2367'}, '1': P5V, '4': None, '5': None}, '+5 V, the scale of the sliders', 'U5')
    b.add('10u', (P5V, GND), 'regulator output')
    b.add('51k', (P5V, 'N5V_FB'), '-5 V inverter')
    b.add('51k', (N5V, 'N5V_FB'), '-5 V inverter')
    b.add('22p', (N5V, 'N5V_FB'), '-5 V inverter compensation')
    b.amp(N5V, 'N5V_FB', GND, '-5 V: +5 V inverted, feeds the sliders')
    b.flags(GND, VCC, VEE, 'REG_IN')
    return b.sheet('power', 'Power entry, +5 V and -5 V')


BOARDS = {BOARD: ('tzdm-sel-v-3u: selectable voltages and signal switch', (_power(), _channels(), _main(), _lamps()))}


def parts(board: str) -> list[tuple[str, Part]]:
    """(sheet name, part) of every real part; a multi-unit part appears once per unit."""
    return [(s.name, p) for s in BOARDS[board][1] for p in s.parts if not p.flag]


def global_nets(board: str) -> set[str]:
    """Nets that more than one sheet uses."""
    where: dict[str, set[str]] = {}
    for sheet, p in parts(board):
        for net in p.pins.values():
            where.setdefault(net, set()).add(sheet)
    return {net for net, sheets in where.items() if net and len(sheets) > 1}


def placed(board: str = BOARD) -> dict[str, dict]:
    """{reference: {kind fields}} of every real part, for boards, parts lists and checks."""
    out: dict[str, dict] = {}
    for _, p in parts(board):
        out.setdefault(p.ref, dict(value=p.value, footprint=p.footprint.split(':')[1], **p.attributes))
    return out


def nets(board: str = BOARD) -> dict[tuple[str, str], str | None]:
    """(reference, pin) to KiCad net name; None is unconnected."""
    shared = global_nets(board)
    return {(p.ref, pin): net if net is None or net in shared else f'/{sheet}/{net}' for sheet, p in parts(board) for pin, net in p.pins.items()}


def plain(net: str) -> str:
    """Net name without its sheet path. The specification never uses one name for two nets."""
    return net.rsplit('/', 1)[-1]
