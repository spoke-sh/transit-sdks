"""Run an installed behavior host against the pinned runtime's replacement oracle."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from sdk.direct_sdk_catalog import c_application, install_beam, install_c, install_dotnet, install_java, install_node, install_python, install_ruby, install_rust
from sdk.paths import ROOT
from storage.tables.direct_table_service import run


def exercise(language, packages, caller, profile, url, restart):
    root = profile.parent / 'installed-station-behavior'
    if language == 'python':
        executable, env, _ = install_python(packages, root)
        host = root / 'behavior_host.py'
        command = [executable, '-IB', host]
    elif language == 'node':
        env, _ = install_node(packages, root)
        host = root / 'behavior_host.mjs'
        command = ['node', host]
    elif language == 'ruby':
        env, _ = install_ruby(packages, root)
        host = root / 'behavior_host.rb'
        command = ['ruby', host]
    elif language in ('c', 'cpp'):
        env, prefix = install_c(packages, root)
        source = 'behavior_host.' + ('c' if language == 'c' else 'cpp')
        command = [c_application(root, (env, prefix), language, source)]
    elif language == 'java':
        env, java = install_java(packages, root, ('BehaviorHost.java',))
        command = [*java, 'BehaviorHost']
    elif language == 'dotnet':
        env, app = install_dotnet(packages, root, ('BehaviorHost.cs',))
        command = ['dotnet', app / 'Consumer.dll']
    elif language in ('erlang', 'elixir'):
        env, classes = install_beam(packages, root, ('beam_behavior_host.erl',), ('elixir_behavior_adapter.ex',))
        if language == 'erlang':
            command = ['erl', '-noshell', '-pa', classes, '-eval',
                       'beam_behavior_host:main(transit_behavior, transit_catalog, transit_document, init:get_plain_arguments()), halt().', '-extra']
        else:
            command = ['elixir', '-pa', classes, '-e',
                       ':beam_behavior_host.main(ElixirBehaviorAdapter, ElixirBehaviorAdapter, ElixirBehaviorAdapter, System.argv())', '--']
    elif language == 'rust':
        env, executable = install_rust(packages, root, 'behavior_host.rs')
        command = [executable]
        (root / 'src/main.rs').write_text("use transit_station_sdk::catalog::behavior::{Session, FailurePolicy};\nfn escape(session: &mut Session<'_>) {\n    let mut escaped = None;\n    let _ = session.step(FailurePolicy::Stop, |turn| { escaped = Some(turn); Ok(()) });\n    drop(escaped);\n}\nfn main() {}")
        rejected = subprocess.run(['cargo', 'check', '--locked', '--offline'], cwd=root, env=env, capture_output=True, text=True)
        assert rejected.returncode and 'borrowed data escapes' in rejected.stderr, rejected.stderr
    else:
        raise ValueError('Unknown installed Station behavior host: ' + language)
    if language in ('python', 'node', 'ruby'):
        shutil.copy2(ROOT / 'tests/sdk/consumers' / language / host.name, host)
    seed = root / 'caller.seed'
    with seed.open('x') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write('1d' * 32)
    cases = ('small', 'large', 'decision', 'dispatch')
    if language in ('java','erlang','elixir'):
        cases += ('exception', 'stop', 'poison')
    for case in cases:
        def phase(name):
            subprocess.run([caller, url, 'station-transaction-' + name + '-' + case, profile], check=True, timeout=180)
        phase('setup')
        binding = Path(f'{profile}.station-{case}.binding')
        original = binding.read_bytes()
        result = subprocess.run([*command, case, url, seed, binding], cwd=root, env=env, timeout=180)
        assert result.returncode == (86 if case == 'dispatch' else 0), result
        restart()
        phase('recover')
        if case == 'large':
            phase('admit')
            restart()
        phase('verify')
        restart()
        phase('verify')
        assert binding.read_bytes() == original


if __name__ == '__main__':
    node, caller, language, packages = sys.argv[1:]
    node, caller, packages = [str(Path(p).resolve(strict=True)) for p in (node, caller, packages)]
    run(node, caller, 'station-transaction', station_case=lambda *args: exercise(language, packages, *args))
