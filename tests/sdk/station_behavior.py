"""Run an installed behavior host against the pinned runtime's replacement oracle."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from sdk.direct_sdk_catalog import install_node, install_python, install_ruby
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
    else:
        raise ValueError('Unknown installed Station behavior host: ' + language)
    shutil.copy2(ROOT / 'tests/sdk/consumers' / language / host.name, host)
    seed = root / 'caller.seed'
    with seed.open('x') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write('1d' * 32)
    for case in ('small', 'large', 'decision', 'dispatch'):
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
