"""Installed direct catalog consumers against the shared fault/restart service."""
from sdk.paths import ROOT
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tarfile
import tomllib
import zipfile

from sdk.artifact_versions import package_text
from sdk.sdk_unified import Consumer



def install_python(wheels, target, *, examples=False):
    """Install the exact packaged Catalog/Query SDK for proofs and benchmarks."""
    target.mkdir()
    packages = target / 'wheels'
    packages.mkdir()
    names = {'transit_client', 'transit_native_client', 'transit_station', 'transit_native_station'}
    artifacts = {}
    if examples: names.add('transit_sdk_examples')
    for path in Path(wheels).glob('*.whl'):
        if path.name.split('-')[0] not in names or path.name.split('-')[1] != package_text('0.0.1', 'python'): continue
        shutil.copy2(path, packages / path.name)
        artifacts[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        if path.name.split('-')[0] == 'transit_station':
            with zipfile.ZipFile(path) as archive:
                for name in ('catalog.py', 'catalog_values.py', 'document_catalog.py', 'document_collection.py', 'document_source.py', 'behavior.py', 'capture.py', 'replay.py', 'relational.py', 'retained.py', '_query_handle.py', 'station-abi.json'):
                    assert archive.read('transit_station/' + name) == (ROOT / 'sdks/python/transit-station/transit_station' / name).read_bytes(), 'Rebuild matching Python wheels'
    assert len(artifacts) == len(names)
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME', 'TRANSIT_LIBRARY_DIR')}
    venv = target / 'venv'
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venv)], env=env, check=True)
    python = str(venv / 'bin/python')
    subprocess.run([sys.executable, '-m', 'pip', '--python', python, 'install', '--no-index', '--find-links', str(packages), package_text('transit-sdk-examples==0.0.1' if examples else 'transit-station==0.0.1', 'python')],
                   env=env, check=True, stdout=subprocess.DEVNULL)
    return python, env, artifacts


def exercise(wheels, root, authority, service, profile, restart, policy):
    target = root / 'installed-python'
    python, env, _ = install_python(wheels, target)
    script = target / 'consumer.py'
    shutil.copy2(ROOT / 'tests/sdk/consumers/python/python_catalog_sdk.py', script)
    history_fixture = target / 'history-fixture.json'
    shutil.copy2(ROOT / 'upstream/packages/zig/transit-catalog/src/fixtures/direct-history-host-v1.json', history_fixture)
    shutil.copy2(ROOT / 'upstream/packages/zig/transit-catalog/src/fixtures/direct-history-metadata-v1.json', target / 'direct-history-metadata-v1.json')
    companion_fixture = target / 'companion-values.json'
    shutil.copy2(ROOT / 'upstream/packages/zig/transit-fuze/src/fixtures/companion-values.json', companion_fixture)
    for test in ('python_catalog_values.py', 'python_relational_values.py'):
        shutil.copy2(ROOT / 'tests/sdk/consumers/python' / test, target / test)
        subprocess.run([python, '-B', str(target / test), str(history_fixture if test == 'python_catalog_values.py' else companion_fixture)], cwd=target, env=env, check=True)
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'], catalog=str(c['scope']['catalog'])), branch='1', audience=c['audience'], principal=941002, role=profile['role'])
    config = target / 'client.json'
    config.write_text(json.dumps(dict(url=authority, service_url=service, connection=connection, seed_file=str(seed))))
    def connect(mode): return Consumer([python, '-B', str(script), mode, str(config)], env, target, read_timeout=180)
    schedule(target, ('sync', 'async'), connect, restart, policy, historical_catalog=True)


def schedule(target, modes, connect, restart, policy, *, retained_sql=True, historical_catalog=False):
    for mode in modes:
        consumer = connect(mode)
        def replace():
            nonlocal consumer
            consumer.child.kill(); consumer.child.wait(timeout=15); consumer.close()
            restart()
            consumer = connect(mode)
        try:
            assert consumer.call({'prepare': {}})['uncertain']
            original = (target / mode / 'original.json').read_bytes()
            intent = (target / mode / 'intent.json').read_bytes()
            replace()
            assert consumer.call({'recover': {}})['retention_uncertain']
            acquisition = (target / mode / 'acquisition.json').read_bytes()
            replace()
            assert consumer.call({'retained': {}})['opened' if retained_sql else 'retained']
            if historical_catalog:
                assert consumer.call({'history_begin': {}})['history_uncertain']
                historical_original = (target / mode / 'history-acquisition.json').read_bytes()
                replace()
                assert consumer.call({'retained': {}})['opened']
                assert consumer.call({'history_recover': {}})['published']
            policy(False)
            try:
                assert consumer.call({'denied': dict(ordinal=0)})['denied']
                if historical_catalog: assert consumer.call({'history_denied': {}})['denied']
            finally: policy(True)
            assert consumer.call({'rows' if retained_sql else 'metadata': {}}) == (dict(rows=9, complete=True) if retained_sql else dict(rows=9, columns=2))
            policy(False)
            try: assert consumer.call({'denied': dict(ordinal=9)})['denied']
            finally: policy(True)
            assert consumer.call({'retire': {}})['original']
            if historical_catalog: assert consumer.call({'history_inspect': {}})['original']
            assert consumer.call({'rows' if retained_sql else 'metadata': {}}) == (dict(rows=9, complete=True) if retained_sql else dict(rows=9, columns=2))
            assert consumer.call({'release': {}})['release_uncertain']
            replace()
            assert consumer.call({'verify': {}})['recovered']
            if historical_catalog:
                assert consumer.call({'history_release': {}})['history_release_uncertain']
                historical_control = (target / mode / 'history-control.json').read_bytes()
                replace()
                assert consumer.call({'history_finish': {}})['released']
                assert (target / mode / 'history-acquisition.json').read_bytes() == historical_original
                assert (target / mode / 'history-control.json').read_bytes() == historical_control
            assert (target / mode / 'original.json').read_bytes() == original
            assert (target / mode / 'intent.json').read_bytes() == intent
            assert (target / mode / 'acquisition.json').read_bytes() == acquisition
        finally: consumer.close()


def install_node(packages, target, *, examples=False):
    """Install the exact packaged Catalog/Query SDK for proofs and benchmarks."""
    target.mkdir()
    copies = target / 'packages'
    copies.mkdir()
    artifacts, dependencies = {}, {}
    names = ('client', 'native-client', 'station', 'native-station')
    if examples:
        names += ('sdk-examples',)
    for name in names:
        path = Path(packages).resolve() / package_text(f'transit-{name}-0.0.1.tgz', 'node')
        copy = copies / path.name
        shutil.copy2(path, copy)
        artifacts[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        dependencies['@transit/' + name] = 'file:' + str(copy)
        if name == 'station':
            with tarfile.open(path) as archive:
                for filename in ('catalog.js', 'behavior.js', 'relational.js', 'contract.json'):
                    assert archive.extractfile('package/dist/' + filename).read() == (ROOT / 'sdks/ts/transit-station-sdk/dist' / filename).read_bytes(), 'Rebuild matching Node packages'
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    manager = json.loads((ROOT / 'package.json').read_text())['packageManager']
    (target / 'package.json').write_text(json.dumps(dict(private=True, type='module', packageManager=manager, dependencies=dependencies, pnpm=dict(overrides=dependencies))))
    env = {k: v for k, v in os.environ.items() if k not in ('NODE_PATH', 'TRANSIT_HOST', 'TRANSIT_LIBRARY_DIR')}
    subprocess.run(['vp', 'env', 'exec', '--package-manager', manager, 'pnpm', 'install', '--prefer-offline', '--ignore-scripts'], cwd=target, env=env, check=True, stdout=subprocess.DEVNULL)
    return env, artifacts


def exercise_node(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-node'
    env, _ = install_node(packages, target)
    script = target / 'consumer.mjs'
    shutil.copy2(ROOT / 'tests/sdk/consumers/node/node_catalog_sdk.mjs', script)
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'], catalog=str(c['scope']['catalog'])), branch='1', audience=c['audience'], principal=941002, role=profile['role'])
    config = target / 'client.json'
    config.write_text(json.dumps(dict(url=authority, service_url=service, connection=connection, seed_file=str(seed))))
    def connect(mode):
        assert mode == 'node'
        return Consumer(['node', str(script), str(config)], env, target, read_timeout=180)
    schedule(target, ('node',), connect, restart, policy, historical_catalog=True)


def install_ruby(packages, target, *, examples=False):
    target.mkdir()
    default = subprocess.check_output(['ruby', '-rrubygems', '-e', 'puts Gem.default_dir'], text=True).strip()
    env = {k: v for k, v in os.environ.items() if k not in ('RUBYLIB', 'RUBYOPT', 'GEM_HOME', 'GEM_PATH', 'TRANSIT_HOST', 'TRANSIT_LIBRARY_DIR')}
    env.update(GEM_HOME=str(target / 'gems'), GEM_PATH=f'{target / "gems"}:{default}')
    files, artifacts = [], {}
    names = ('transit-client-0.0.1.gem', 'transit-native-client-0.0.1-x86_64-linux.gem',
             'transit-station-0.0.1.gem', 'transit-native-station-0.0.1-x86_64-linux.gem')
    if examples:
        names += ('transit-sdk-examples-0.0.1.gem',)
    for name in (package_text(item, 'ruby') for item in names):
        path = target / name
        shutil.copy2(Path(packages) / name, path)
        artifacts[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        files.append(str(path))
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    subprocess.run(['gem', 'install', '--local', '--no-document', '--ignore-dependencies', *files], env=env, cwd=target, check=True, stdout=subprocess.DEVNULL)
    installed = target / package_text('gems/gems/transit-station-0.0.1/lib/transit/station', 'ruby')
    for filename in ('catalog.rb', 'catalog_values.rb', 'bridge.rb', 'contract.json', 'schemas.json'):
        assert (installed / filename).read_bytes() == (ROOT / 'sdks/ruby/transit-station/lib/transit/station' / filename).read_bytes(), 'Rebuild matching Ruby gems'
    return env, artifacts


def exercise_ruby(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-ruby'
    env, _ = install_ruby(packages, target)
    for test in ('ruby_catalog_values.rb', 'ruby_schema_values.rb', 'ruby_catalog_sdk.rb'):
        shutil.copy2(ROOT / 'tests/sdk/consumers/ruby' / test, target / test)
    subprocess.run(['ruby', str(target / 'ruby_catalog_values.rb')], env=env, cwd=target, check=True)
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'], catalog=str(c['scope']['catalog'])), branch='1', audience=c['audience'], principal=941002, role=profile['role'])
    config = target / 'client.json'
    config.write_text(json.dumps(dict(url=authority, service_url=service, connection=connection, seed_file=str(seed))))
    def connect(mode):
        assert mode == 'ruby'
        return Consumer(['ruby', str(target / 'ruby_catalog_sdk.rb'), str(config)], env, target, read_timeout=180)
    schedule(target, ('ruby',), connect, restart, policy, retained_sql=False)


def install_java(packages, target, source_names=(), *, examples=False):
    target.mkdir()
    library = target / 'lib'
    library.mkdir()
    artifacts = {}
    names = ['transit-client', 'transit-native-client', 'transit-station-sdk', 'transit-native-station', 'gson']
    if examples:
        names.append('transit-sdk-examples')
    for name in names:
        filename = 'gson-2.12.1.jar' if name == 'gson' else package_text(f'{name}-0.0.1.jar', 'java')
        destination = library / filename
        shutil.copy2(Path(packages) / filename, destination)
        artifacts[filename] = hashlib.sha256(destination.read_bytes()).hexdigest()
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    env = {k: v for k, v in os.environ.items() if k not in ('CLASSPATH', 'JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS', 'JDK_JAVA_OPTIONS', 'TRANSIT_HOST', 'TRANSIT_LIBRARY_DIR')}
    with zipfile.ZipFile(library / package_text('transit-station-sdk-0.0.1.jar', 'java')) as archive:
        assert archive.read('io/transit/sdk/station/contract.json') == (ROOT / 'sdks/java/transit-station-sdk/resources/io/transit/sdk/station/contract.json').read_bytes()
    sources = [target / name for name in source_names]
    for source in sources: shutil.copy2(ROOT / 'tests/sdk/consumers/java' / source.name, source)
    classes = target / 'classes'
    classes.mkdir()
    if sources:
        subprocess.run(['javac', '--release', '21', '-Xlint:all', '-Werror', '-cp', str(library / '*'), '-d', str(classes), *map(str, sources)], cwd=target, env=env, check=True)
    for source in sources: source.unlink()
    classpath = str(classes) + os.pathsep + str(library / '*')
    return env, ['java', '-ea', f'-Djava.io.tmpdir={target}', '-cp', classpath]


def exercise_java(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-java'
    env, java = install_java(packages, target, ('JavaCatalogSdk.java', 'JavaCatalogValues.java', 'JavaLogicalValues.java', 'JavaSchemaValues.java'))
    library = target / 'lib'
    subprocess.run([*java, 'JavaSchemaValues'], cwd=target, env=env, check=True)
    faults = target / 'faults'
    faults.mkdir()
    with zipfile.ZipFile(library / package_text('transit-native-station-0.0.1.jar', 'java')) as archive:
        (faults / 'native-host').write_bytes(archive.read('io/transit/nativestation/transit-station-host'))
    (faults / 'native-host').chmod(0o700)
    shutil.copy2(ROOT / 'upstream/tests/catalog/tables/direct_catalog_port_host.py', faults / 'host')
    (faults / 'host').chmod(0o700)
    subprocess.run([*java, 'io.transit.sdk.station.JavaCatalogValues', str(faults)], cwd=target, env=env, check=True, timeout=90)
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'], catalog=str(c['scope']['catalog'])), branch='1', audience=c['audience'], principal=941002, role=profile['role'])
    config = target / 'client.json'
    config.write_text(json.dumps(dict(url=authority, service_url=service, connection=connection, seed_file=str(seed))))
    def connect(mode):
        assert mode == 'java'
        return Consumer([*java, 'JavaCatalogSdk', str(config)], env, target, read_timeout=180)
    schedule(target, ('java',), connect, restart, policy, retained_sql=False)


def install_dotnet(packages, target, sources_to_build=(), *, examples=False):
    import xml.etree.ElementTree as ET
    target.mkdir()
    source, feed = target / 'source', target / 'feed'
    source.mkdir(); feed.mkdir()
    artifacts = {}
    names = ('Transit.Client', 'Transit.Native.Client', 'Transit.Station.Sdk', 'Transit.Native.Station')
    if examples:
        names += ('Transit.Sdk.Examples',)
    for name in names:
        filename = package_text(f'{name}.0.0.1.nupkg', 'dotnet')
        destination = feed / filename
        shutil.copy2(Path(packages) / filename, destination)
        artifacts[filename] = hashlib.sha256(destination.read_bytes()).hexdigest()
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    env = {k: v for k, v in os.environ.items() if k not in ('TRANSIT_LIBRARY_DIR', 'LD_LIBRARY_PATH', 'LIBRARY_PATH')}
    env.update(NUGET_PACKAGES=str(target / 'packages'), DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1')
    project = source / 'Consumer.csproj'
    project.write_text(package_text('''<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><TargetFramework>net8.0</TargetFramework><OutputType>Exe</OutputType><ImplicitUsings>enable</ImplicitUsings><Nullable>enable</Nullable><TreatWarningsAsErrors>true</TreatWarningsAsErrors></PropertyGroup>
<ItemGroup><PackageReference Include="Transit.Client" Version="[0.0.1]" /><PackageReference Include="Transit.Station.Sdk" Version="[0.0.1]" /></ItemGroup>
</Project>''', 'dotnet'))
    if examples:
        document = ET.parse(project)
        ET.SubElement(document.getroot().find('ItemGroup'),'PackageReference',Include='Transit.Sdk.Examples',Version=package_text('[0.0.1]', 'dotnet'))
        document.write(project,encoding='utf-8',xml_declaration=True)
        (source / 'Program.cs').write_text('await Transit.Sdk.Examples.CounterMain.Main(args);\n')
    configuration = ET.Element('configuration')
    sources = ET.SubElement(configuration, 'packageSources')
    ET.SubElement(sources, 'clear')
    ET.SubElement(sources, 'add', key='local-built', value=str(feed))
    ET.ElementTree(configuration).write(source / 'NuGet.Config', encoding='utf-8', xml_declaration=True)
    for name in sources_to_build:
        shutil.copy2(ROOT / 'tests/sdk/consumers/dotnet' / name, source / name)
    subprocess.run(['dotnet', 'restore', project.name, '--configfile', 'NuGet.Config'], cwd=source, env=env, check=True)
    app = target / 'app'
    subprocess.run(['dotnet', 'build', project.name, '--no-restore', '-c', 'Release', '-o', str(app)], cwd=source, env=env, check=True)
    shutil.rmtree(source); shutil.rmtree(target / 'packages')
    return env, app


def exercise_dotnet(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-dotnet'
    env, app = install_dotnet(packages, target, ('DotnetCatalogSdk.cs', 'DotnetCatalogValues.cs', 'DotnetLogicalValues.cs', 'DotnetSchemaValues.cs'))
    subprocess.run(['dotnet', str(app / 'Consumer.dll'), 'values', str(target)], cwd=target, env=env, check=True, timeout=45)
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'], catalog=str(c['scope']['catalog'])), branch='1', audience=c['audience'], principal=941002, role=profile['role'])
    config = target / 'client.json'
    config.write_text(json.dumps(dict(url=authority, service_url=service, connection=connection, seed_file=str(seed))))
    def connect(mode):
        assert mode == 'dotnet'
        return Consumer(['dotnet', str(app / 'Consumer.dll'), str(config)], env, target, read_timeout=180)
    schedule(target, ('dotnet',), connect, restart, policy, retained_sql=False)


def install_rust(packages, target, source=None, *, examples=False, example_codecs=False, modules=()):
    target.mkdir()
    names = ('transit-client', 'transit-native-client', 'transit-station-sdk', 'transit-native-station')
    artifacts = {}
    if examples or example_codecs: names += ('transit-sdk-examples-rust',)
    for name in names:
        filename = package_text(f'{name}-0.0.1.crate', 'rust')
        destination = target / filename
        shutil.copy2(Path(packages) / filename, destination)
        artifacts[filename] = hashlib.sha256(destination.read_bytes()).hexdigest()
        with tarfile.open(destination) as archive: archive.extractall(target / 'vendor', filter='data')
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    for filename in ('catalog.rs', 'catalog/behavior.rs', 'catalog/capture.rs', 'catalog/replay.rs', 'catalog/document.rs', 'bridge.rs', 'contract.json'):
        assert (target / package_text('vendor/transit-station-sdk-0.0.1/src', 'rust') / filename).read_bytes() == (ROOT / 'sdks/rust/transit-station-sdk/src' / filename).read_bytes(), 'Rebuild matching Rust crates'
    (target / 'src').mkdir()
    if examples:
        # Build the installed package's declared executable with the locked dependencies.
        (target / 'src/main.rs').write_text('fn main() {}\n')
    else:
        shutil.copy2(ROOT / 'tests/sdk/consumers/rust' / source, target / 'src/main.rs')
        for name in modules:
            shutil.copy2(ROOT / 'tests/sdk/consumers/rust' / name, target / 'src' / name)
    manifest = '[package]\nname = "transit-direct-catalog-proof"\nversion = "0.1.0"\nedition = "2024"\n[dependencies]\ntransit-client = "=0.0.1"\ntransit-station-sdk = "=0.0.1"\nserde_json = { version = "=1.0.145", features = ["arbitrary_precision"] }\n'
    if examples or example_codecs:
        manifest += 'transit_sdk_examples = { package = "transit-sdk-examples-rust", version = "=0.0.1" }\n'
    manifest += '[patch.crates-io]\n'
    manifest += ''.join(f'{name} = {{ path = "vendor/{name}-0.0.1" }}\n' for name in names)
    (target / 'Cargo.toml').write_text(package_text(manifest, 'rust'))
    lock = target / package_text('vendor/transit-station-sdk-0.0.1/Cargo.lock', 'rust')
    shutil.copy2(lock, target / 'Cargo.lock')
    env = {k:v for k,v in os.environ.items() if k not in ('TRANSIT_LIBRARY_DIR', 'LD_LIBRARY_PATH', 'LIBRARY_PATH')}
    env['RUSTFLAGS'] = '-Dwarnings'
    env['CARGO_INCREMENTAL'] = '0'
    subprocess.run(['cargo', 'test', '--offline', '-p', 'transit-station-sdk', '--lib'], cwd=target, env=env, check=True)
    def registry(path): return {(p['name'],p['version'],p['checksum']) for p in tomllib.loads(path.read_text())['package'] if 'source' in p}
    selected = registry(target / 'Cargo.lock')
    assert selected and selected <= registry(lock)
    assert not any(name.startswith('arrow-') for name,_,_ in selected)
    build = ['cargo', 'build', '--locked', '--offline']
    if examples: build.extend(['-p','transit-sdk-examples-rust','--bin','transit-rust-counter'])
    subprocess.run(build, cwd=target, env=env, check=True)
    executable = target / 'consumer'
    name = 'transit-rust-counter' if examples else 'transit-direct-catalog-proof'
    shutil.copy2(target / 'target/debug' / name, executable)
    return env, executable


def reject_rust_consumer(target, env, source, diagnostic):
    """Require the intended borrow or type error in the installed SDK."""
    (target / 'src/main.rs').write_text(source + '\nfn main() {}\n')
    rejected = subprocess.run(['cargo', 'check', '--locked', '--offline'],
                              cwd=target, env=env, capture_output=True, text=True)
    assert rejected.returncode and diagnostic in rejected.stderr, rejected.stderr[-4096:]


def exercise_rust(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-rust'
    env, executable = install_rust(packages, target, 'rust_catalog_sdk.rs')
    reject_rust_consumer(target, env,
        "fn overlap(client: &mut transit_station_sdk::catalog::Client) { let a = &mut *client; let b = &mut *client; a.describe().unwrap(); b.describe().unwrap(); }",
        'cannot borrow `*client` as mutable more than once')
    reject_rust_consumer(target, env,
        "fn reused(client: transit_station_sdk::catalog::Client) { client.close().unwrap(); client.close().unwrap(); }",
        'use of moved value: `client`')
    shutil.rmtree(target / 'vendor'); shutil.rmtree(target / 'target'); shutil.rmtree(target / 'src')
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'],catalog=str(c['scope']['catalog'])),branch='1',audience=c['audience'],principal=941002,role=profile['role'])
    config = target / 'client.json'
    config.write_text(json.dumps(dict(url=authority,service_url=service,connection=connection,seed_file=str(seed),expected_authority=c['authority'])))
    def connect(mode):
        assert mode == 'rust'
        return Consumer([str(executable),str(config)],env,target,read_timeout=180)
    schedule(target,('rust',),connect,restart,policy,retained_sql=False)


def install_beam(packages, target, erlang_sources=(), elixir_sources=(), *, examples=False):
    target.mkdir()
    library, classes = target / 'lib', target / 'classes'
    library.mkdir(); classes.mkdir()
    names = ('transit_native_client','transit_client','transit_client_elixir','transit_native_station','transit_station_sdk','transit_station_elixir')
    if examples: names += ('transit_sdk_examples_erlang','transit_sdk_examples_elixir')
    artifacts = {}
    for name in names:
        filename = package_text(f'{name}-0.0.1.tar.gz', 'beam')
        destination = target / filename
        shutil.copy2(Path(packages) / filename,destination)
        artifacts[filename] = hashlib.sha256(destination.read_bytes()).hexdigest()
        with tarfile.open(destination) as archive: archive.extractall(library,filter='data')
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    assert (library / package_text('transit_station_sdk-0.0.1/priv/contract.json', 'beam')).read_bytes() == (ROOT / 'sdks/beam/transit-station-sdk/priv/contract.json').read_bytes()
    env = {k:v for k,v in os.environ.items() if k not in ('ERL_LIBS','ERL_FLAGS','TRANSIT_HOST','TRANSIT_LIBRARY_DIR')}
    env.update(ERL_LIBS=str(library),ERL_FLAGS='+S 2:2 +SDcpu 1 +SDio 1')
    for name in erlang_sources:
        source = target / name
        shutil.copy2(ROOT / 'tests/sdk/consumers/beam' / name,source)
        subprocess.run(['erlc','-Werror','-o',str(classes),str(source)],cwd=target,env=env,check=True)
        source.unlink()
    for name in elixir_sources:
        source = target / name
        shutil.copy2(ROOT / 'tests/sdk/consumers/elixir' / name, source)
        subprocess.run(['elixirc', '--warnings-as-errors', '-pa', str(classes), '-o', str(classes), str(source)], cwd=target, env=env, check=True)
        source.unlink()
    return env, classes


def exercise_beam(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-beam'
    env, classes = install_beam(packages, target,
        ('beam_catalog_controller.erl','beam_catalog_values.erl','beam_schema_values.erl','beam_logical_values.erl'),
        ('elixir_catalog_adapter.ex',))
    library = target / 'lib'
    def command(mode,module):
        if mode == 'erlang': return ['erl','-noshell','-pa',str(classes),'-eval',f'{module}:main(transit_catalog, init:get_plain_arguments()), halt().','-extra']
        assert mode == 'elixir'
        return ['elixir','-pa',str(classes),'-e',f':{module}.main(ElixirCatalogAdapter, System.argv())','--']
    faults = target / 'faults'
    faults.mkdir()
    shutil.copy2(library / package_text('transit_native_station-0.0.1/priv/transit-station-host', 'beam'),faults / 'native-host')
    shutil.copy2(ROOT / 'upstream/tests/catalog/tables/direct_catalog_port_host.py',faults / 'host'); (faults / 'host').chmod(0o700)
    for mode in ('erlang','elixir'):
        subprocess.run([*command(mode,'beam_catalog_values'),str(faults)],cwd=target,env=env,check=True,timeout=150)
    shutil.rmtree(faults)
    seed = target / 'caller.seed'; seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']
    connection = dict(scope=dict(c['scope'],catalog=str(c['scope']['catalog'])),branch='1',audience=c['audience'],principal=941002,role=profile['role'])
    def connect(mode):
        config = target / f'client-{mode}.json'
        config.write_text(json.dumps(dict(url=authority,service_url=service,connection=connection,seed_file=str(seed),mode=mode)))
        return Consumer([*command(mode,'beam_catalog_controller'),str(config)],env,target,read_timeout=180)
    schedule(target,('erlang','elixir'),connect,restart,policy,retained_sql=False)


class DirectCConsumer(Consumer):
    def send(self, action):
        name, = action
        assert name in ('prepare', 'recover', 'retained', 'denied', 'metadata', 'retire', 'release', 'verify', 'close')
        self.child.stdin.write(name + '\n'); self.child.stdin.flush()


def install_c(packages, target, *, examples=False):
    target.mkdir()
    prefix = target / 'installed'
    artifacts = {}
    for source in sorted(Path(packages).glob('*.tar.gz')):
        if not examples and source.name.startswith('transit-sdk-examples-'): continue
        artifact = target / source.name
        shutil.copy2(source, artifact)
        artifacts[source.name] = hashlib.sha256(artifact.read_bytes()).hexdigest()
        with tarfile.open(artifact) as archive: archive.extractall(prefix, filter='data')
    assert len(artifacts) == (8 if examples else 6)
    (target / 'artifacts.json').write_text(json.dumps(artifacts))
    for path in ('sdks/c/transit-station/include/transit/catalog.h', 'sdks/c/transit-station/include/transit/behavior.h',
                 'sdks/c/transit-station/include/transit/capture.h', 'sdks/c/transit-station/include/transit/retained.h', 'sdks/c/transit-station/include/transit/document_change.h', 'sdks/c/transit-station/include/transit/definition_station.h',
                 'sdks/cpp/transit-station-sdk/include/transit/catalog.hpp', 'sdks/cpp/transit-station-sdk/include/transit/catalog_values.hpp', 'sdks/cpp/transit-station-sdk/include/transit/retained.hpp'):
        assert (prefix / 'include/transit' / Path(path).name).read_bytes() == (ROOT / path).read_bytes(), 'Rebuild matching C/C++ artifacts'
    env = {k: v for k, v in os.environ.items() if k not in ('TRANSIT_LIBRARY_DIR', 'LD_LIBRARY_PATH', 'LIBRARY_PATH', 'CPATH', 'CPLUS_INCLUDE_PATH', 'C_INCLUDE_PATH')}
    env['PKG_CONFIG_PATH'] = str(prefix / 'lib/pkgconfig')
    return env, prefix


def c_flags(env, language):
    return shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'transit-station-' + language], text=True, env=env))


def c_application(target, prefix_env, language, source):
    env, _ = prefix_env
    compiler, standard = ('cc', 'c11') if language == 'c' else ('c++', 'c++17')
    flags = c_flags(env, language)
    shutil.copy2(ROOT / 'tests/sdk/consumers' / language / source, target / source)
    output = target / Path(source).stem
    subprocess.run(['zig', compiler, '-std=' + standard, '-Wall', '-Wextra', '-Werror', source, *flags, '-lpthread', '-o', output],
                   cwd=target, env=env, check=True)
    (target / source).unlink()
    return output


def exercise_c(packages, root, authority, service, profile, restart, policy):
    target = root / 'installed-c'
    env, prefix = install_c(packages, target)
    for language, source in (('c', 'c_catalog_sdk.c'), ('cpp', 'cpp_catalog_sdk.cpp')):
        shutil.copy2(ROOT / 'tests/sdk/catalog_sdk_io.h', target / 'catalog_sdk_io.h')
        c_application(target, (env, prefix), language, source).rename(target / language)
        if language == 'cpp':
            for name in ('Client', 'Compiled', 'SavedIntent', 'Reference', 'SnapshotAcquisition', 'Snapshot', 'DocumentOriginal'):
                probe = target / 'copy.cpp'
                probe.write_text(f'#include <transit/catalog.hpp>\nvoid copy(transit::sdk::station::catalog::{name} &value) {{ auto other = value; }}')
                rejected = subprocess.run(['zig', 'c++', '-std=c++17', '-fsyntax-only', str(probe), f'-I{prefix / "include"}'], cwd=target, env=env, capture_output=True, text=True)
                assert rejected.returncode and 'deleted' in rejected.stderr
                probe.unlink()
    (target / 'catalog_sdk_io.h').unlink()
    from sdk.consumers.c.c_catalog_values import run as boundary_checks
    boundary_checks(target / 'faults', prefix, c_flags(env, 'cpp'), env)
    seed = target / 'caller.seed'
    seed.write_text('7b'*32); seed.chmod(0o600)
    c = profile['catalog']; s = c['scope']
    def connect(mode):
        directory = target / (mode + '-state')
        directory.mkdir(exist_ok=True)
        return DirectCConsumer([str(target / mode), mode, authority, str(seed), str(s['realm']), '941002', str(c['audience']), str(s['resource']), str(s['catalog']), str(directory), service, str(profile['role'])], env, target, read_timeout=180)
    # Executable and saved-state directories have different names; the schedule
    # snapshots only immutable original files, then kills each consumer/node.
    def state_connect(mode): return connect(mode.removesuffix('-state'))
    schedule(target, ('c-state', 'cpp-state'), state_connect, restart, policy, retained_sql=False)
