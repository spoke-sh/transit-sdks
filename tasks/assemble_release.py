"""Validate the SDK release against both clean checkouts before combining the archives."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

from prepare import ROOT, RUNTIME, git, revision, verify

LANGUAGES = {'python', 'node', 'rust', 'ruby', 'c', 'java', 'dotnet', 'beam', 'go'}


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def assemble(directory, sdk_revision, identity, definition):
    version = identity['release']
    zig = f'transit-sdk-zig-{version}-source.tar.gz'
    assets = {}
    for architecture in ('x86_64', 'aarch64'):
        source = directory / architecture
        path = source / 'sdk-manifest.json'
        manifest = json.loads(path.read_text())
        expected = dict(release=version, identity=identity, definition=definition, sdk_revision=sdk_revision,
                        source_revision=identity['source_revision'], target=f'{architecture}-linux-gnu.2.28')
        for key, value in expected.items():
            if manifest.get(key) != value:
                raise ValueError(f'{architecture} SDK {key} mismatch')
        if set(manifest['packages']) != LANGUAGES or not all(manifest['packages'].values()):
            raise ValueError(f'incomplete {architecture} package set')
        names = {f'transit-sdk-{language}-{version}-linux-{architecture}.tar.gz' for language in LANGUAGES} | {zig}
        if set(manifest['assets']) != names or {p.name for p in source.iterdir()} != names | {path.name}:
            raise ValueError(f'unexpected {architecture} archive set')
        for name, digest in manifest['assets'].items():
            if Path(name).name != name or sha256(source / name) != digest:
                raise ValueError(f'archive checksum/path mismatch: {name}')
            if name == zig and zig in assets:
                if digest != sha256(assets[zig]):
                    raise ValueError('Zig source closure differs between native runners')
            else:
                assets[name] = source / name
        assets['sdk-manifest.json' if architecture == 'x86_64' else 'sdk-manifest-linux-aarch64.json'] = path

    output = directory / 'release'
    output.mkdir()
    for name, source in assets.items():
        shutil.copyfile(source, output / name)
    (output / 'SHA256SUMS').write_text(''.join(f'{sha256(output / name)}  {name}\n' for name in sorted(assets)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    verify(RUNTIME, revision())
    if git(ROOT, 'status', '--porcelain'):
        raise SystemExit('SDK assembly requires a clean checkout')
    sys.path.insert(0, str(RUNTIME / 'tasks'))
    from release_identity import current
    definition = json.loads((RUNTIME / 'contracts/transit-v1.schema.json').read_text())['x-transit']['definition']
    assemble(args.directory, git(ROOT, 'rev-parse', 'HEAD'), current(RUNTIME, clean=True), definition)
