"""Build the SDK-owned C wrappers with the native client's target profile."""
import json
from pathlib import Path
import subprocess
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'upstream/tests'))
from harness.native_artifacts import nix_linker, portable_target, runtime_library_path

if __name__ == '__main__':
    command = ['zig', 'build', 'prefix', '-Doptimize=ReleaseSafe']
    if os.environ.get('CI_NATIVE_BUNDLE_DIR'):
        command += [f'-Dtarget={portable_target()}', '-Dcpu=baseline',
                    f'-Ddynamic-linker={nix_linker()[0]}', f'-Dfixture-rpath={runtime_library_path()}']
    output = subprocess.check_output(command, cwd=ROOT / 'bindings')
    print(json.loads(output)['prefix'])
