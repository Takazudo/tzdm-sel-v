#!/usr/bin/env python3
"""Project symbol, footprint and 3D model library.

    python3 library.py --sources DIR           # rebuild from checkouts of the source repositories, DIR/tzdm-vcf and so on
    python3 library.py --check                 # offline: committed files match the receipt and the generated files
    python3 library.py --check --sources DIR   # also rebuild from the checkouts and compare

The symbols, footprints and package models are copies from other tzdm repositories with only the names changed: pads and drills are untouched.
Generated here: the footprint of the toggle switch with solder lugs, which no other module uses yet, and the body of the SOIC-14 package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_geometry  # noqa: E402
import spec  # noqa: E402
from core import block  # noqa: E402

LIBDIR = HERE.parent / 'lib'
FOLDER = 'hardware/shared/lib'
SOURCES = {'tzdm-central': 'b46d0cfaaf9d0c74decf9b75eb257cc141b65c34', 'tzdm-vcf': '0e8b5e21c8665f6e3d6af399e34c75a4b75d65ec',
           'tzdm-sh': '6bd83ac5d3f794d5124314f849248c4e1be99a44', 'tzdm-ar': '1312067a19f3621bbef1624a6eede21ef1bd256c', 'tzdm-ao': '492d44b047e875a93a7e71c1cd9624344e79564b'}
SYM, RECEIPT = f'{spec.LIB}.kicad_sym', 'library-receipts.json'
SYMBOLS = {'PJ301CM': 'tzdm-central',
           **dict.fromkeys(('OPA4197IPWR', 'OPA2197IDR', 'D_Schottky', 'BAV99', 'Conn_02x05_Odd_Even', 'Polyfuse', 'R', 'C', 'PWR_FLAG', 'PTL30', 'RV09AF'), 'tzdm-vcf'),
           'UA78L05ACDR': 'tzdm-sh', 'Toggle_SPDT': 'tzdm-ar'}
# The same symbol for another package or termination of the part.
RENAMED = {'OPA4197IPWR': (('OPA4197IPWR', 'OPA4197IDR'), ('TSSOP-14_4.4x5mm_P0.65mm', spec.QUAD_FP)),
           'Toggle_SPDT': (('"2MS3T1B1M2QES"', '"2MS3T1B1M1QES-5"'), ('Toggle_Dailywell_2MS_T1B1M2', spec.TOGGLE_FP))}
FOOTPRINTS = sorted({fp for _, _, fp, *_ in spec.LINES.values()} - {spec.TOGGLE_FP})
MESHES = [fp for fp in FOOTPRINTS if fp not in spec.THROUGH_FP | {spec.QUAD_FP}]
WRLS = ('IC_SOIC-8_3.9x4.9', 'IC_SOT-23')
QUAD_WRL = 'IC_SOIC-14_3.9x8.7'
# Files that do not come from tzdm-vcf.
ORIGIN = {spec.JACK_FP: 'tzdm-central', spec.QUAD_FP: 'tzdm-ao'}

# Lugs of 1.52 x 0.51 mm, 2.54 mm apart, wide side across the row (maker's drawing). The slots leave 0.38 mm in both directions, a project choice.
TOGGLE = f'''(footprint "{spec.TOGGLE_FP}"
 (version 20260206) (generator "pcbnew") (generator_version "10.0") (layer "F.Cu")
 (descr "Dailywell 2MS1/2MS3 T1 B1 M1, solder lugs in plated slots; bushing-axis origin; pad 3 is at the left; slot and pad are a project choice")
 (property "Reference" "REF**" (at 0 -4.5) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
 (property "Value" "{spec.TOGGLE_FP}" (at 0 4.5) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
 (attr through_hole)
 (fp_rect (start -4.065 -2.54) (end 4.065 2.54) (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab"))
 (fp_circle (center 0 0) (end 3 0) (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab"))
 (pad "3" thru_hole oval (at -2.54 0) (size 1.6 2.6) (drill oval 0.9 1.9) (layers "*.Cu" "*.Mask"))
 (pad "2" thru_hole oval (at 0 0) (size 1.6 2.6) (drill oval 0.9 1.9) (layers "*.Cu" "*.Mask"))
 (pad "1" thru_hole oval (at 2.54 0) (size 1.6 2.6) (drill oval 0.9 1.9) (layers "*.Cu" "*.Mask"))
 (fp_rect (start -4.32 -2.8) (end 4.32 2.8) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))
 (model "${{KIPRJMOD}}/../../shared/lib/{spec.LIB}.3dshapes/{spec.TOGGLE_FP}.wrl" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))
)
'''


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def footprint_file(fp: str) -> str:
    return f'{spec.LIB}.pretty/{fp}.kicad_mod'


def shape_file(fp: str) -> str:
    return f'{spec.LIB}.3dshapes/{fp}.wrl'


def show(sources: Path, repo: str, path: str) -> bytes:
    return subprocess.run(['git', '-C', str(sources / repo), 'show', f'{SOURCES[repo]}:{path}'], check=True, capture_output=True).stdout


def copied(sources: Path, name: str) -> tuple[bytes, dict]:
    """(bytes, receipt) of one library file, taken from its source repository."""
    repo = ORIGIN.get(Path(name).stem, 'tzdm-vcf')
    path = f'catalog/footprints/{Path(name).name}' if repo == 'tzdm-central' else f'{FOLDER}/{name.replace(spec.LIB, repo)}'
    raw = show(sources, repo, path)
    data, change = raw.replace(repo.encode(), spec.LIB.encode()) if name.endswith('.kicad_mod') else raw, 'library name only'
    if name == footprint_file(spec.QUAD_FP):
        data, change = raw.replace(b'${KICAD10_3DMODEL_DIR}/Package_SO.3dshapes/SOIC-14_3.9x8.7mm_P1.27mm.step', f'${{KIPRJMOD}}/../../shared/lib/{shape_file(QUAD_WRL)}'.encode()), 'path of the 3D model only'
    return data, {'repository': repo, 'from': path, 'source_sha256': sha(raw), 'change': 'none' if raw == data else change}


def generated() -> dict[str, tuple[bytes, str]]:
    """Files that need no source: {name: (bytes, script)}. The part shapes read their footprints from the library folder."""
    geometry = 'hardware/shared/gen/model_geometry.py'
    return {footprint_file(spec.TOGGLE_FP): (TOGGLE.encode(), 'hardware/shared/gen/library.py'), **{shape_file(fp): (model_geometry.wrl(fp).encode(), geometry) for fp in model_geometry.KIND},
            shape_file(QUAD_WRL): (model_geometry.quad_wrl().encode(), geometry), f'packages/{spec.QUAD_FP}.glb': (model_geometry.quad_glb(), geometry)}


def symbol(texts: dict[str, str], name: str, repo: str) -> str:
    text = block(texts[repo], f'(symbol "{name}"')
    for old, new in RENAMED.get(name, ()):
        text = text.replace(old, new)
    return text.replace(repo, spec.LIB)


def symbol_library(repo: str) -> str:
    return 'catalog/symbols/PJ301CM.kicad_sym' if repo == 'tzdm-central' else f'{FOLDER}/{repo}.kicad_sym'


def build(sources: Path) -> dict[str, bytes]:
    texts = {repo: show(sources, repo, symbol_library(repo)).decode() for repo in sorted(set(SYMBOLS.values()))}
    symbols = [symbol(texts, name, repo) for name, repo in SYMBOLS.items()]
    out = {SYM: ('(kicad_symbol_lib\n  (version 20241209)\n  (generator "tzdm_sel_v_library")\n  (generator_version "10.0")\n  '
                 + '\n  '.join(symbols) + '\n)\n').encode()}
    origin = {SYM: {'from': 'symbols of the source repositories',
                    'source_sha256': {f'{r}: {symbol_library(r)}': sha(t.encode()) for r, t in texts.items()}}}
    for name in [*map(footprint_file, FOOTPRINTS), *map(shape_file, WRLS), *(f'packages/{fp}.glb' for fp in MESHES)]:
        out[name], origin[name] = copied(sources, name)
    for name, (data, script) in generated().items():
        out[name], origin[name] = data, {'generated_by': script}
    receipt = {'sources': {repo: {'repository': f'https://github.com/Takazudo/{repo}', 'commit': commit} for repo, commit in SOURCES.items()},
               'files': {k: {'sha256': sha(v)} | origin[k] for k, v in sorted(out.items())}}
    return out | {RECEIPT: (json.dumps(receipt, indent=2) + '\n').encode()}


def check() -> list[str]:
    receipt = json.loads((LIBDIR / RECEIPT).read_text())
    problems = [f'{k}: differs from the receipt' for k, v in receipt['files'].items() if sha((LIBDIR / k).read_bytes()) != v['sha256']]
    present = {str(p.relative_to(LIBDIR)) for p in LIBDIR.rglob('*') if p.is_file()}
    problems += [f'{k}: not in the receipt' for k in sorted(present - set(receipt['files']) - {RECEIPT})]
    problems += [f'{name}: differs from {script}' for name, (data, script) in generated().items() if (LIBDIR / name).read_bytes() != data]
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--sources', type=Path, metavar='DIR')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if not a.check and not a.sources:
        ap.error('--sources DIR is required to rebuild')
    if not a.check:                 # the part shapes read their footprints
        for name in map(footprint_file, model_geometry.KIND):
            (LIBDIR / name).parent.mkdir(parents=True, exist_ok=True)
            (LIBDIR / name).write_bytes(TOGGLE.encode() if name == footprint_file(spec.TOGGLE_FP) else copied(a.sources, name)[0])
    files = build(a.sources) if a.sources else {}
    if a.check:
        problems = check() + [f'{k}: differs from a rebuild' for k, v in files.items() if (LIBDIR / k).read_bytes() != v]
        for p in problems:
            print('FAIL', p)
        if not problems:
            print('PASS library matches its receipt' + (' and a rebuild from its sources' if files else ''))
        return 1 if problems else 0
    for k, v in files.items():
        (LIBDIR / k).parent.mkdir(parents=True, exist_ok=True)
        (LIBDIR / k).write_bytes(v)
    print(f'{len(files)} files written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
