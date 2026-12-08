#!/usr/bin/env python3
"""Materialize and verify archived research-entity and citation-graph JSON."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from partitioned_research_json import metadata, reconstruction_info, view_files
from task_defaults import TRANSPORT_PREFIXES, digest as bytes_digest, restore_archived

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'temp/export-rebuild/catalog.json'


def sha256(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def restore_inputs(staging, objects, inputs):
    for name, digest in inputs.items():
        descriptor = objects[digest]
        source = ROOT / descriptor['path']
        destination = staging / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with source.open('rb') as handle:
            sparse = handle.read(64).startswith(TRANSPORT_PREFIXES)
        if sparse:
            raw = restore_archived(source.read_bytes())
            require(len(raw) == descriptor['bytes'] and bytes_digest(raw) == digest,
                    f'Frozen input differs: {source.relative_to(ROOT)}')
            destination.write_bytes(raw)
            continue
        require(source.stat().st_size == descriptor['bytes'] and sha256(source) == digest,
                f'Frozen input differs: {source.relative_to(ROOT)}')
        try:
            os.link(source, destination)
        except OSError:
            shutil.copyfile(source, destination)


def verify_view(exports, name, expected):
    entry = exports / f'{name}.json'
    require(sha256(entry) == expected['entry_sha256'], f'{name}: pointer SHA-256 differs')
    saved_index = ROOT / 'temp/exports' / expected['index']
    require(sha256(saved_index) == expected['index_sha256'], f'{name}: retained index SHA-256 differs')
    index, _ = metadata(entry)
    require(sha256(exports / expected['index']) == expected['index_sha256'],
            f'{name}: rebuilt index SHA-256 differs')
    counts = {key: items['records'] for key, items in index['collections'].items()}
    require(counts == expected['counts'], f'{name}: collection counts differ')
    files = view_files(entry)
    # This recomputes every part hash and count, ordered IDs, and the logical JSON digest.
    logical = reconstruction_info(entry)
    for field in ('logical_sha256', 'logical_bytes'):
        require(logical[field] == expected[field], f'{name}: {field} differs')
    return files, {**logical, 'files': len(files), 'counts': counts}


def verify_published_parts(generated, parts):
    files = []
    total_records = 0
    for part in parts:
        path = generated / part['path']
        require(path.stat().st_size == part['bytes'] and sha256(path) == part['sha256'],
                f'{part["path"]}: published file bytes differ')
        payload = json.loads(path.read_bytes())
        count = len(payload['records'])
        require(count == part['records'], f'{part["path"]}: published record count differs')
        files.append(path)
        total_records += count
    return files, {'files': len(files), 'records': total_records}


def rebuild(recipe, objects, output):
    if output.exists():
        raise FileExistsError(f'Output directory already exists: {output}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.research-exports-', dir=output.parent) as scratch:
        scratch = Path(scratch)
        inputs = scratch / 'inputs'
        generated = scratch / 'generated'
        restore_inputs(inputs, objects, recipe['inputs'])
        subprocess.run(
            [sys.executable, '-B', str(inputs / 'scripts/export_run.py'), '--repo', str(inputs),
             '--checkpoint', recipe['checkpoint'], '--output-dir', str(generated),
             '--report', str(scratch / 'generation.json')],
            cwd=inputs, check=True, stdout=subprocess.DEVNULL,
        )
        files = []
        report = {}
        for name, expected in recipe['views'].items():
            verified, report[name] = verify_view(generated / 'temp/exports', name, expected)
            files.extend(verified)
        if 'published_parts' in recipe:
            verified, report['published_parts'] = verify_published_parts(generated, recipe['published_parts'])
            files.extend(verified)
        staged = scratch / 'verified'
        for file in files:
            dest = staged / file.relative_to(generated)
            dest.parent.mkdir(parents=True, exist_ok=True)
            file.rename(dest)
        if output.exists():
            raise FileExistsError(f'Output directory already exists: {output}')
        staged.rename(output)
    return report


def main():
    catalog = json.loads(CATALOG.read_bytes())
    require(catalog['schema_version'] == 1, 'Unsupported reconstruction catalog version')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', choices=sorted(catalog['checkpoints']), default='CP-0016')
    parser.add_argument('--output-dir', required=True, type=Path, help='A new directory outside the checkout')
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if output == ROOT or ROOT in output.parents:
        parser.error('--output-dir must be outside the checkout')
    recipe = catalog['checkpoints'][args.checkpoint]
    result = rebuild(recipe, catalog['objects'], output)
    print(json.dumps({'checkpoint': args.checkpoint, 'input_commit': recipe['input_commit'],
                      'output_dir': str(output), 'verified': result}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
