"""Run an installed caller against the runtime's authenticated RPC peer and replacement owner."""
from pathlib import Path
import shutil
import subprocess
import sys

from runtime.station.transactional_rpc import METHODS, qualify
from sdk.direct_sdk_catalog import install_node, install_python
from sdk.paths import ROOT
from storage.tables.direct_table_service import run


def exercise(worker, language, packages, caller, profile, url, restart):
    root = profile.parent / 'installed-capture'
    if language == 'python':
        executable, env, _ = install_python(packages, root)
        host = root / 'capture_host.py'
        command = [executable, '-IB', host]
    elif language == 'node':
        env, _ = install_node(packages, root)
        host = root / 'capture_host.mjs'
        command = ['node', host]
    else:
        raise ValueError('Unknown installed capture caller: ' + language)
    shutil.copy2(ROOT / 'tests/sdk/consumers' / language / host.name, host)

    def consumer(phase, endpoint, base):
        subprocess.run([*command, phase, endpoint, base], cwd=root, env=env,
                       check=True, timeout=180)

    qualify(worker, *METHODS[0], caller, profile, url, restart, consumer=consumer)


if __name__ == '__main__':
    node, caller, worker, language, packages = sys.argv[1:]
    node, caller, worker, packages = [str(Path(p).resolve(strict=True)) for p in (node, caller, worker, packages)]
    run(node, caller, 'station-transaction', station_case=lambda *args: exercise(worker, language, packages, *args))
