"""The front panel on paper at its real size, to try the room for fingers and plugs before a panel is made."""
from __future__ import annotations

import layout as L
import model_geometry as G
import panel_art as A
from shapely.affinity import translate
from shapely.geometry import LineString, Point, Polygon, box

PAGE = (210.0, 297.0)               # A4, mm
TOP = 45.0                          # y of the upper end of both panels
CARD, PLAN = 32.0, 122.0            # x of the panel to cut out and of the drawing with plugs
LINE = 0.15
PLUGS = (8.0, 10.0)
LEVER_ANGLE = 15.0                  # trial, as in test/fit.py; the drawing of the toggle prints no angle


def _outline(shape, width=LINE):
    return shape.boundary.buffer(width / 2)


def _dashed(shape, dash=0.8, gap=0.6):
    ring = shape.exterior
    out, at = [], 0.0
    while at < ring.length:
        out.append(LineString([ring.interpolate(at + dash * k / 4) for k in range(5)]).buffer(LINE / 2))
        at += dash + gap
    return out


def shapes(face: A.Panel) -> list:
    """Everything that is black on the page, in page millimetres from the top left corner."""
    metal = A.cut(face)
    cross = [LineString(line).buffer(0.05) for p in face.parts for line in (((p.x - 1, p.y), (p.x + 1, p.y)), ((p.x, p.y - 1), (p.x, p.y + 1)))]
    out = [translate(s, CARD, TOP) for s in (_outline(metal), A.draw(face).difference(_outline(metal)), *cross)]
    tan = 0.26794919243112          # of LEVER_ANGLE
    plan = [_outline(metal)]
    for p in face.parts:
        if p.ref in L.JACKS:
            plan += [_outline(Point(p.x, p.y).buffer(G.P['jack']['washer_d'] / 2)), _outline(Point(p.x, p.y).buffer(PLUGS[0] / 2), 0.3), *_dashed(Point(p.x, p.y).buffer(PLUGS[1] / 2))]
        elif p.ref in L.TOGGLES:
            toggle = G.P['toggle']
            tip, half = toggle['lever_h'] * tan, toggle['lever_d'] / 2
            plan += [_outline(Point(p.x, p.y).buffer(toggle['nut_d'] / 2))] + [_outline(Point(p.x + k * tip, p.y).buffer(half), 0.3) for k in (-1, 0, 1)]
        elif not p.window:
            plan.append(Point(p.x, p.y).buffer(G.P['small']['shaft_d'] / 2))
    out += [translate(s, PLAN, TOP) for s in plan]
    ruler = TOP + L.PANEL_H + 14
    out += [box(CARD, ruler, CARD + 100, ruler + LINE)] + [box(CARD + 10 * k, ruler - (3 if k % 5 == 0 else 1.5), CARD + 10 * k + LINE, ruler) for k in range(11)]
    write = lambda x, y, value, size=3.2, weight=600: out.append(A.text(x, y, value, size, weight, 0.05, 'start'))
    write(CARD, 20, f'tzdm-{face.name} front panel, 1:1', 5.0, 700)
    write(CARD, 28, 'Print at 100 %, without "fit to page". Check the ruler: it is 100 mm long.')
    write(CARD, 33, 'Trial paper from the drawings of the makers. Not a drawing for manufacture.')
    write(CARD, TOP - 3, 'Cut out and lay on a case')
    write(PLAN, TOP - 3, 'Plugs and switch lever')
    write(CARD, ruler + 6, '100 mm')
    for n, line in enumerate(('Right: thin circle = 9 mm washer, thick circle = 8 mm plug, dashed circle = 10 mm plug.', 'Three small circles at the switch = end of its lever at the left, in the middle and at the right.', 'The maker prints no angle for the lever: 15 degrees are assumed.',
                              'Try it: hold an 8 mm and a 10 mm plug on OUT 3 and MAIN, and move a finger over the switch.')):
        write(CARD, ruler + 14 + 5 * n, line, 2.8)
    return out


def _polygons(shape):
    return [shape] if isinstance(shape, Polygon) else [g for g in getattr(shape, 'geoms', ()) if isinstance(g, Polygon)]


def pdf(face: A.Panel) -> bytes:
    """One A4 page with filled outlines only: no fonts, no date, the same bytes on every run."""
    scale = 72 / 25.4
    body = [f'{scale:.6f} 0 0 {-scale:.6f} 0 {PAGE[1] * scale:.4f} cm 0 g']
    for shape in shapes(face):
        path = []
        for polygon in _polygons(shape.simplify(0.01)):
            for ring in (polygon.exterior, *polygon.interiors):
                points = [f'{x:.3f} {y:.3f}' for x, y in list(ring.coords)[:-1]]
                path.append(f'{points[0]} m ' + ' '.join(f'{p} l' for p in points[1:]) + ' h')
        if path:
            body.append('\n'.join(path) + '\nf*')
    stream = '\n'.join(body).encode()
    size = ' '.join(f'{v * scale:.3f}' for v in PAGE)
    objects = [b'<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size}] /Contents 4 0 R /Resources << >> >>'.encode(), b'<< /Length %d >>\nstream\n%s\nendstream' % (len(stream), stream),
               f'<< /Title (tzdm-{face.name} front panel 1:1) >>'.encode()]
    out, at = b'%PDF-1.4\n', []
    for n, text in enumerate(objects, 1):
        at.append(len(out))
        out += b'%d 0 obj\n%s\nendobj\n' % (n, text)
    table = b''.join(b'%010d 00000 n \n' % a for a in at)
    return out + b'xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R /Info 5 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, table, len(objects) + 1, len(out))
