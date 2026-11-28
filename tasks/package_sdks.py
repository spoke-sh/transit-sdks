#!/usr/bin/env python3
"""Archive matching language packages and the public Zig source dependency closure."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import sys

from prepare import ROOT, RUNTIME, verify, revision
from zig_source import stage_sources

sys.path.append(str(RUNTIME / "tasks"))
from package_release import archive, sha256
from release_identity import current


def package(packages, output, notices):
    manifest = json.loads((packages / 'sdk-manifest.json').read_text())
    verify(RUNTIME, revision())
    sdk_revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    identity = current(RUNTIME, clean=True)
    version = identity['release']
    if (subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT)
            or manifest['sdk_revision'] != sdk_revision or manifest['identity'] != identity
            or manifest['source_revision'] != identity['source_revision'] or manifest['release'] != version):
        raise ValueError('SDK packages do not match the clean SDK and runtime source pair')
    epoch = identity['source_date_epoch']
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('SDK archive output must be empty')
    with tempfile.TemporaryDirectory(prefix='transit-sdk-archive-') as temporary:
        temporary = Path(temporary)
        for language, files in manifest['packages'].items():
            stage = temporary / language
            stage.mkdir()
            for name, expected in files.items():
                source = packages / name
                if not source.resolve().is_relative_to(packages.resolve()) or sha256(source) != expected:
                    raise ValueError(f'SDK package checksum/path mismatch: {name}')
                shutil.copy2(source, stage / source.name)
            shutil.copytree(notices, stage / 'notices')
            shutil.copy2(packages / 'sdk-manifest.json', stage / 'sdk-manifest.json')
            architecture = manifest['target'].split('-')[0]
            name = f'transit-sdk-{language}-{version}-linux-{architecture}'
            archive(stage, output / f'{name}.tar.gz', name, epoch)
        # The public Zig manifest has relative shared-package dependencies.
        # Ship their tracked closure, preserving paths, and the real consumer.
        stage = temporary / 'zig'
        stage_sources(stage, identity)
        shutil.copytree(notices, stage / 'notices')
        # The Zig source closure is identical on every native packaging runner.
        # Its provenance must not include another language's native build paths,
        # target or binary hashes.
        source_manifest = {key: manifest[key] for key in (
            'version', 'release', 'source_revision', 'sdk_revision', 'identity', 'definition', 'compiler')}
        (stage / 'sdk-manifest.json').write_text(json.dumps(source_manifest, indent=2) + '\n')
        name = f'transit-sdk-zig-{version}-source'
        archive(stage, output / f'{name}.tar.gz', name, epoch)
    manifest['assets'] = {path.name: sha256(path) for path in sorted(output.iterdir())}
    (output / 'sdk-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'Packaged SDK release assets: {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--notices', required=True, type=Path)
    args = parser.parse_args()
    package(args.packages.resolve(), args.output.resolve(), args.notices.resolve())
