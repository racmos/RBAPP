"""Rebuild the dependency licence tables of docs/licensing.md (F12-h S1).

Run it with the project's virtual environment, from the repository root, after `npm ci` in frontend/:

    venv/bin/python scripts/licenses.py            # print the generated blocks
    venv/bin/python scripts/licenses.py --write    # replace them in docs/licensing.md
    venv/bin/python scripts/licenses.py --check    # exit 1 when docs/licensing.md is stale

Licences come only from the installed metadata (Python: importlib.metadata of the running interpreter;
npm: frontend/node_modules/<package>/package.json); nothing is fetched from the network. A licence
that is not on the permissive list is marked "Owner review" and listed under "Needs owner review":
the script never judges it. Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import re
import sys
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / 'docs' / 'licensing.md'
REQUIREMENTS = ROOT / 'requirements.txt'
PACKAGE_JSON = ROOT / 'frontend' / 'package.json'
NODE_MODULES = ROOT / 'frontend' / 'node_modules'

BLOCKS = ('python', 'npm-dependencies', 'npm-dev-dependencies', 'needs-review')
PERMISSIVE = frozenset({
    'MIT', 'MIT-0', 'MIT-CMU', 'BSD-2-Clause', 'BSD-3-Clause', '0BSD', 'Apache-2.0', 'ISC', 'OFL-1.1',
    'Unlicense', 'CC0-1.0', 'Python-2.0', 'PSF-2.0', 'Zlib', 'BlueOak-1.0.0', 'MIT License', 'BSD License',
    'Apache Software License', 'ISC License (ISCL)',
})
MAX_LICENSE_FIELD = 64
HEADER = '| Package | Version | Licence | Status |\n|---|---|---|---|\n'

Metadata = Mapping[str, object]
Lookup = Callable[[str], Optional[Metadata]]


def installed_metadata(name: str) -> Optional[Metadata]:
    """The metadata of an installed distribution as a plain mapping, or None when it is not installed."""
    try:
        meta = importlib.metadata.metadata(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    return {
        'License-Expression': meta.get('License-Expression'),
        'License': meta.get('License'),
        'Classifier': meta.get_all('Classifier') or [],
    }


def python_licence(meta: Metadata) -> str:
    """License-Expression, else a one-line License field, else the License classifiers, else UNKNOWN."""
    expression = (meta.get('License-Expression') or '').strip()
    if expression:
        return expression
    field = (meta.get('License') or '').strip()
    if field and '\n' not in field and len(field) <= MAX_LICENSE_FIELD:
        return field
    classifiers = [str(c).split('::')[-1].strip() for c in meta.get('Classifier') or []
                   if str(c).startswith('License ::')]
    return ' OR '.join(classifiers) if classifiers else 'UNKNOWN'


def parse_requirements(text: str) -> list[tuple[str, str]]:
    """`(name, version)` of every `name==version` line; extras and comments dropped."""
    pins = []
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if not line or '==' not in line:
            continue
        name, version = line.split('==', 1)
        pins.append((re.sub(r'\[.*\]', '', name).strip(), version.strip()))
    return pins


def python_rows(requirements_text: str, lookup: Lookup) -> list[tuple[str, str, str]]:
    rows = []
    for name, version in parse_requirements(requirements_text):
        meta = lookup(name)
        rows.append((name, version, python_licence(meta) if meta is not None else 'missing'))
    return rows


def npm_licence(manifest: Mapping[str, object]) -> str:
    licence = manifest.get('license')
    if isinstance(licence, dict):
        licence = licence.get('type')
    if isinstance(licence, str) and licence.strip():
        return licence.strip()
    licences = manifest.get('licenses')
    if isinstance(licences, list):
        names = [item.get('type') if isinstance(item, dict) else item for item in licences]
        names = [str(name) for name in names if name]
        if names:
            return ' OR '.join(names)
    return 'UNKNOWN'


def npm_rows(dependencies: Mapping[str, str], node_modules: Path) -> list[tuple[str, str, str]]:
    rows = []
    for name, version in dependencies.items():
        manifest = node_modules / name / 'package.json'
        if not manifest.is_file():
            rows.append((name, version, 'missing'))
            continue
        rows.append((name, version, npm_licence(json.loads(manifest.read_text(encoding='utf-8')))))
    return rows


def is_permissive(licence: str) -> bool:
    """Every part of an AND expression, or any part of an OR expression, is on the permissive list."""
    text = licence.strip()
    while text.startswith('(') and text.endswith(')'):
        text = text[1:-1].strip()
    if ' AND ' in text:
        return all(is_permissive(part) for part in text.split(' AND '))
    if ' OR ' in text:
        return any(is_permissive(part) for part in text.split(' OR '))
    return text.strip('() ') in PERMISSIVE


def status(licence: str) -> str:
    return 'OK' if is_permissive(licence) else 'Owner review'


def table(rows: Iterable[tuple[str, str, str]]) -> str:
    return HEADER + ''.join(f'| {name} | {version} | {licence} | {status(licence)} |\n'
                            for name, version, licence in rows)


def review_list(groups: Iterable[tuple[str, list[tuple[str, str, str]]]]) -> str:
    lines = [f'- {name} {version} ({group}): {licence}\n'
             for group, rows in groups for name, version, licence in rows if not is_permissive(licence)]
    return ''.join(lines) if lines else 'None.\n'


def generate(requirements_text: str, package: Mapping[str, Mapping[str, str]], node_modules: Path,
             lookup: Lookup) -> dict[str, str]:
    python = python_rows(requirements_text, lookup)
    shipped = npm_rows(package.get('dependencies', {}), node_modules)
    tools = npm_rows(package.get('devDependencies', {}), node_modules)
    return {
        'python': table(python),
        'npm-dependencies': table(shipped),
        'npm-dev-dependencies': table(tools),
        'needs-review': review_list([('Python', python), ('npm, shipped', shipped),
                                     ('npm dev tool, not shipped', tools)]),
    }


def _block_pattern(block: str) -> re.Pattern[str]:
    return re.compile(rf'(<!-- BEGIN {re.escape(block)} \(generated by scripts/licenses\.py\) -->\n)'
                      rf'(.*?)(<!-- END {re.escape(block)} -->)', re.DOTALL)


def replace_blocks(doc: str, blocks: Mapping[str, str]) -> str:
    for block, body in blocks.items():
        pattern = _block_pattern(block)
        if not pattern.search(doc):
            raise ValueError(f'docs block "{block}" has no markers')
        doc = pattern.sub(lambda match: match.group(1) + body + match.group(3), doc, count=1)
    return doc


def stale_blocks(doc: str, blocks: Mapping[str, str]) -> list[str]:
    stale = []
    for block, body in blocks.items():
        match = _block_pattern(block).search(doc)
        if not match or match.group(2) != body:
            stale.append(block)
    return stale


def missing_from_doc(doc: str, pins: Iterable[tuple[str, str]]) -> list[str]:
    """`name version` of every pin without a `| name | version |` table row in the doc."""
    return [f'{name} {version}' for name, version in pins
            if not re.search(rf'^\| {re.escape(name)} \| {re.escape(version)} \|', doc, re.MULTILINE)]


def main(argv: Optional[list[str]] = None, lookup: Lookup = installed_metadata) -> int:
    parser = argparse.ArgumentParser(description='Rebuild the dependency licence tables of docs/licensing.md.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true', help='replace the generated blocks in the doc')
    mode.add_argument('--check', action='store_true', help='exit 1 when the doc differs from the metadata')
    parser.add_argument('--doc', type=Path, default=DOC)
    parser.add_argument('--requirements', type=Path, default=REQUIREMENTS)
    parser.add_argument('--package-json', type=Path, default=PACKAGE_JSON)
    parser.add_argument('--node-modules', type=Path, default=NODE_MODULES)
    args = parser.parse_args(argv)

    if not args.node_modules.is_dir():
        print('frontend/node_modules not found: run npm ci in frontend/ first', file=sys.stderr)
        return 2
    package = json.loads(args.package_json.read_text(encoding='utf-8'))
    blocks = generate(args.requirements.read_text(encoding='utf-8'), package, args.node_modules, lookup)

    if args.write or args.check:
        with open(args.doc, encoding='utf-8', newline='') as handle:
            doc = handle.read()
        if args.check:
            stale = stale_blocks(doc, blocks)
            for block in stale:
                print(f'docs block "{block}" is stale: run venv/bin/python scripts/licenses.py --write',
                      file=sys.stderr)
            return 1 if stale else 0
        try:
            updated = replace_blocks(doc, blocks)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 1
        with open(args.doc, 'w', encoding='utf-8', newline='') as handle:
            handle.write(updated)
        return 0

    for block in BLOCKS:
        print(f'<!-- {block} -->')
        print(blocks[block], end='')
    return 0


if __name__ == '__main__':
    sys.exit(main())
