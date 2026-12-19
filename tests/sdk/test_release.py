"""Validate portable SDK relocation and architecture-independent Zig packaging."""
import json
import hashlib
import os
from pathlib import Path
import runpy
import struct
import sys
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
for directory in (ROOT / 'tasks', ROOT / 'bindings'):
    sys.path.insert(0, str(directory))
try:
    assemble = runpy.run_path(str(ROOT / 'tasks/assemble_release.py'))['assemble']
    package = runpy.run_path(str(ROOT / 'tasks/package_sdks.py'))['package']
    describe = runpy.run_path(str(ROOT / 'upstream/tasks/release_identity.py'))['describe']
    release_module = runpy.run_path(str(ROOT / 'bindings/release.py'))
    relocate = release_module['relocate']
    INTERPRETERS = release_module['INTERPRETERS']
finally:
    del sys.path[:2]



class Assembly(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.sdk = 'b' * 40
        self.identity = describe('0.0.1', 'a' * 40, 1, 'nightly', '20261201')
        self.version = self.identity['release']
        self.definition = 'c' * 64
        self.zig = f'transit-sdk-zig-{self.version}-source.tar.gz'
        for arch in ('x86_64', 'aarch64'):
            target = self.directory / arch
            target.mkdir()
            languages = ('python', 'node', 'rust', 'ruby', 'c', 'java', 'dotnet', 'beam', 'go')
            names = [f'transit-sdk-{language}-{self.version}-linux-{arch}.tar.gz' for language in languages]
            names.append(self.zig)
            for name in names:
                (target / name).write_text(name)
            data = dict(release=self.version, identity=self.identity, definition=self.definition,
                        sdk_revision=self.sdk, source_revision=self.identity['source_revision'],
                        target=arch + '-linux-gnu.2.28', packages={key: {'file': 'digest'} for key in languages},
                        assets={name: hashlib.sha256(name.encode()).hexdigest() for name in names})
            (target / 'sdk-manifest.json').write_text(json.dumps(data))

    def combine(self):
        assemble(self.directory, self.sdk, self.identity, self.definition)

    def test_publishes_only_verified_sdk_archives_and_manifests(self):
        self.combine()
        output = self.directory / 'release'
        self.assertEqual(len(list(output.glob('*.tar.gz'))), 19)
        self.assertEqual(len(list(output.glob('sdk-manifest*.json'))), 2)
        self.assertEqual(len((output / 'SHA256SUMS').read_text().splitlines()), 21)
        subprocess.run(['sha256sum', '--check', '--quiet', 'SHA256SUMS'], cwd=output, check=True)

    def test_foreign_sources_and_missing_language_are_rejected_before_copy(self):
        for arch in ('x86_64', 'aarch64'):
            path = self.directory / arch / 'sdk-manifest.json'
            data = json.loads(path.read_text())
            for field in ('release', 'identity', 'definition', 'source_revision', 'sdk_revision', 'target', 'packages'):
                path.write_text(json.dumps(data | {field: 'foreign'}))
                with self.subTest(arch=arch, field=field), self.assertRaises(ValueError):
                    self.combine()
                self.assertFalse((self.directory / 'release').exists())
            path.write_text(json.dumps(data))

    def test_altered_corrupt_and_unexpected_archives(self):
        target = self.directory / 'aarch64'
        extra = target / 'runtime.tar.gz'
        extra.touch()
        with self.assertRaisesRegex(ValueError, 'archive set'):
            self.combine()
        extra.unlink()
        (target / self.zig).write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.combine()
        path = target / 'sdk-manifest.json'
        data = json.loads(path.read_text())
        data['assets'][self.zig] = hashlib.sha256(b'other').hexdigest()
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Zig source'):
            self.combine()
        self.assertFalse((self.directory / 'release').exists())


class SdkRelease(unittest.TestCase):
    def test_zig_source_archive_is_identical_across_native_runners(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = root / "sdk"
            runtime = sdk / "upstream"
            base = (ROOT / "VERSION").read_text()
            for checkout, files in [
                (runtime, {"VERSION": base, "third_party/vendor/build.zig.zon": '.{ .version = "0.0.1" }',
                           "examples/work-items/main.zig": "application", "examples/work-items/build.zig": "runtime"}),
                (sdk, {"VERSION": base, ".gitignore": "/upstream/", "examples/work-items/build.zig": "public SDK",
                       "sdks/zig/build.zig.zon": '.{ .version = "' + base.strip() + '" }'}),
            ]:
                for name, value in files.items():
                    path = checkout / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(value)
                for args in (["init", "-q"], ["add", "."], ["-c", "user.name=Fixture",
                             "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgSign=false",
                             "commit", "-qm", "Fixture"]):
                    subprocess.run(["git", *args], cwd=checkout, check=True)
            def head(checkout):
                return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
            runtime_revision = head(runtime)
            epoch = int(subprocess.check_output(["git", "show", "-s", "--format=%ct"], cwd=runtime))
            identity = describe(base.strip(), runtime_revision, epoch, "nightly", "20261029")
            selection = root / "identity.json"
            selection.write_text(json.dumps(identity))
            notices = root / "notices"
            notices.mkdir()
            (notices / "LICENSE").write_text("notices")
            archives = []
            stage_sources = package.__globals__["stage_sources"]
            with patch.dict(package.__globals__, ROOT=sdk, RUNTIME=runtime, revision=lambda: runtime_revision), \
                    patch.dict(stage_sources.__globals__, ROOT=sdk), \
                    patch.dict(os.environ, TRANSIT_RELEASE_IDENTITY=str(selection)):
                for arch in ("x86_64", "aarch64"):
                    inputs, output = root / arch, root / (arch + "-out")
                    inputs.mkdir()
                    asset = inputs / "native.bin"
                    asset.write_text(arch)
                    manifest = dict(version=1, release=identity["release"], source_revision=runtime_revision,
                                    sdk_revision=head(sdk), identity=identity, definition=[1] * 32, compiler="pinned",
                                    target=arch + "-linux-gnu.2.28", packages={"c": {asset.name: hashlib.sha256(asset.read_bytes()).hexdigest()}})
                    record = inputs / "sdk-manifest.json"
                    record.write_text(json.dumps(manifest | {"sdk_revision": runtime_revision}))
                    with self.assertRaisesRegex(ValueError, "source pair"):
                        package(inputs, output, notices)
                    record.write_text(json.dumps(manifest))
                    package(inputs, output, notices)
                    archive, = output.glob("transit-sdk-zig-*.tar.gz")
                    archives.append(archive.read_bytes())
                    prefix = archive.name.removesuffix(".tar.gz") + "/"
                    with tarfile.open(archive) as bundle:
                        def content(name):
                            return bundle.extractfile(prefix + name).read().decode()
                        self.assertEqual(content("examples/work-items/build.zig"), "public SDK")
                        self.assertEqual(content("examples/work-items/main.zig"), "application")
                        self.assertEqual(content("VERSION").strip(), identity["release"])
                        self.assertIn(identity["package_versions"]["zig"], content("sdks/zig/build.zig.zon"))
                        self.assertIn("0.0.1", content("upstream/third_party/vendor/build.zig.zon"))
                        self.assertNotIn("target", json.loads(content("sdk-manifest.json")))
            self.assertEqual(*archives)

    def test_staged_pins_do_not_change_external_dependencies_or_addresses(self):
        rewrite = runpy.run_path(str(ROOT / 'bindings/package_metadata.py'))['rewrite']
        identity = describe('0.0.1', 'a' * 40, 123, 'nightly', '20261029')
        with patch.dict(rewrite.__globals__, {'IDENTITY': identity}):
            result = rewrite(b'{"version":"0.0.1","dependencies":{"@transit/client":"workspace:0.0.1",'
                             b'"external":"0.0.1"}}', 'node', 'package.json')
            package = json.loads(result)
            self.assertEqual(package['version'], identity['release'])
            self.assertEqual(package['dependencies']['@transit/client'], 'workspace:' + identity['release'])
            self.assertEqual(package['dependencies']['external'], '0.0.1')
            text = rewrite(b'"0.0.1" http://127.0.0.1:123 Transit.Client.0.0.1.nupkg 0.0.10', 'dotnet').decode()
            self.assertIn('http://127.0.0.1:123', text)
            self.assertIn('Transit.Client.' + identity['release'] + '.nupkg', text)
            self.assertTrue(text.endswith('0.0.10'))
            lock = b'version = 4\n[[package]]\nname = "external"\nversion = "0.0.1"\n[[package]]\nname = "transit-client"\nversion = "0.0.1"\n'
            changed = rewrite(lock, 'rust', 'Cargo.lock').decode()
            self.assertIn('name = "external"\nversion = "0.0.1"', changed)
            self.assertIn('name = "transit-client"\nversion = "' + identity['release'] + '"', changed)

    def test_c_packages_reject_mixed_profiles_and_changed_definitions(self):
        with patch.object(sys, "path", [str(ROOT / "bindings"), *sys.path]):
            build = runpy.run_path(str(ROOT / "bindings/build_c.py"))["build"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def prefix(family):
                output = root / family
                (output / "contracts").mkdir(parents=True)
                for name in ("client", "station"):
                    (output / "contracts" / (name + ".json")).write_text('{"definition":"current"}')
                (output / "build.json").write_text(json.dumps(dict(
                    set=family, optimize="safe", target="x86_64-linux-gnu", cpu="baseline",
                    resolved_cpu="x86_64", compiler="fixture", runtime_library_path=None)))
                return output
            client, sdk = prefix("clients"), prefix("c-sdk")
            metadata = sdk / "build.json"
            original = metadata.read_text()
            metadata.write_text(original.replace('"safe"', '"debug"'))
            with self.assertRaisesRegex(SystemExit, "build input: optimize"):
                build(root / "output", client, sdk)
            metadata.write_text(original)
            (sdk / "contracts/client.json").write_text('{"definition":"foreign"}')
            with self.assertRaisesRegex(SystemExit, "contract definition"):
                build(root / "output", client, sdk)

    def elf(self, path, *, load=True, dynamic=False, interpreter=None, needed=(), runpath=None):
        strings = bytearray(b'\x00')
        offsets = {}
        for item in (*needed, *( [runpath] if runpath else [] )):
            offsets[item] = len(strings)
            strings.extend(item.encode() + b'\x00')
        segment_kinds = ([1] if load else []) + ([2] if dynamic else []) + ([3] if interpreter else [])
        table_offset = 64 + 56 * len(segment_kinds)
        strtab_offset = table_offset
        payload = bytearray()
        segments = []
        if dynamic:
            payload.extend(strings)
            dyn_offset = table_offset + len(payload)
            entries = [(5, strtab_offset), (10, len(strings))]
            entries.extend((1, offsets[item]) for item in needed)
            if runpath:
                entries.append((29, offsets[runpath]))
            entries.append((0, 0))
            dyn_bytes = b''.join(struct.pack('<Qq', tag, value) for tag, value in entries)
            payload.extend(dyn_bytes)
            segments.append((2, dyn_offset, len(dyn_bytes)))
        if interpreter:
            interp_offset = table_offset + len(payload)
            interp_bytes = interpreter.encode() + b'\x00'
            payload.extend(interp_bytes)
            segments.append((3, interp_offset, len(interp_bytes)))
        total_size = table_offset + len(payload)
        if load:
            segments.insert(0, (1, 0, total_size))
        header = struct.pack('<16sHHIQQQIHHHHHH', b'\x7fELF\x02\x01\x01' + bytes(9),
                             3 if dynamic and not interpreter else 2, 62, 1, 0,
                             64 if segments else 0, 0, 0, 64, 56, len(segments), 0, 0, 0)
        phdrs = b''.join(struct.pack('<IIQQQQQQ', kind, 4, start, start, start, length, length, 8)
                         for kind, start, length in segments)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(header + phdrs + payload)

    def test_relocate_patches_dynamic_artifacts_and_preserves_static_fixtures(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / 'tools'
            tools.mkdir()
            calls = root / 'patchelf.jsonl'
            patchelf = tools / 'patchelf'
            patchelf.write_text(
                f'#!{sys.executable}\n'
                'import json, struct, sys\n'
                'from pathlib import Path\n'
                'assert sys.argv[1] == "--set-rpath"\n'
                'target = Path(sys.argv[3])\n'
                'data = target.read_bytes()\n'
                'phoff, _, _, _, phentsize, phnum = struct.unpack_from("<QQIHHH", data, 32)\n'
                'kinds = {struct.unpack_from("<I", data, phoff + i * phentsize)[0] for i in range(phnum)}\n'
                'if 2 not in kinds:\n'
                '    sys.stderr.write("patchelf: cannot find section \'.dynamic\'.\\n")\n'
                '    sys.exit(1)\n'
                f'with Path({str(calls)!r}).open("a") as handle:\n'
                '    handle.write(json.dumps([sys.argv[2], target.name]) + "\\n")\n'
            )
            patchelf.chmod(0o700)
            source = root / 'source'
            interpreter = INTERPRETERS['x86_64']
            self.elf(source / 'lib/libtransit_client.so', dynamic=True, needed=('libc.so.6',))
            self.elf(source / 'bin/transit-station-host', dynamic=True, interpreter=interpreter,
                     needed=('libtransit_client.so', 'libc.so.6'))
            self.elf(source / 'tests/native-client-fixture')
            (source / 'lib/libtransit_sdk_examples_c.a').write_bytes(b'!<arch>\n')
            static_before = (source / 'tests/native-client-fixture').read_bytes()
            artifacts = ['lib/libtransit_client.so', 'lib/libtransit_sdk_examples_c.a',
                         'bin/transit-station-host', 'tests/native-client-fixture']
            (source / 'build.json').write_text(json.dumps({
                'optimize': 'safe',
                'target': 'x86_64-linux-gnu.2.28',
                'artifacts': artifacts,
            }))
            env = os.environ | {'PATH': f'{tools}:{os.environ["PATH"]}'}
            with patch.dict(relocate.__globals__, {'ARCHITECTURE': 'x86_64'}), patch.dict(os.environ, env, clear=True):
                relocate(source, root / 'portable')
            recorded = [json.loads(line) for line in calls.read_text().splitlines()]
            self.assertEqual(recorded, [
                ['$ORIGIN', 'libtransit_client.so'],
                ['$ORIGIN/../lib', 'transit-station-host'],
            ])
            self.assertEqual((root / 'portable/tests/native-client-fixture').read_bytes(), static_before)

            cases = [
                ('no-load', {'load': False}, 'no loadable ELF segments'),
                ('interp-without-dynamic', {'interpreter': interpreter}, 'no dynamic section'),
                ('foreign-needed', {'dynamic': True, 'needed': ('libforeign.so.1',)}, 'undeclared native dependency'),
                ('nix-runpath', {'dynamic': True, 'runpath': '/nix/store/foreign/lib'}, 'nonportable loader or library search path'),
                ('foreign-interp', {'dynamic': True, 'interpreter': '/fixture/ld-linux.so'}, 'unexpected native interpreter'),
            ]
            for label, kwargs, expected in cases:
                with self.subTest(case=label):
                    bad = root / f'bad-{label}'
                    self.elf(bad / 'bin/broken', **kwargs)
                    (bad / 'build.json').write_text(json.dumps({
                        'optimize': 'safe',
                        'target': 'x86_64-linux-gnu.2.28',
                        'artifacts': ['bin/broken'],
                    }))
                    with patch.dict(relocate.__globals__, {'ARCHITECTURE': 'x86_64'}), patch.dict(os.environ, env, clear=True):
                        with self.assertRaisesRegex(ValueError, expected):
                            relocate(bad, root / f'out-{label}')


if __name__ == '__main__':
    unittest.main()
