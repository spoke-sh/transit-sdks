"""Build a real application outside the checkout through the public Zig SDK."""
from tasks.zig_source import stage_sources
from pathlib import Path
import json
import subprocess
import tempfile


with tempfile.TemporaryDirectory(prefix='transit-sdk-zig-') as directory:
    target = Path(directory)
    # Copy source only: no cache, generated outputs, local data or sibling app
    # build artifacts can satisfy this consumer's declared dependencies.
    stage_sources(target)
    application = target / 'examples/work-items'
    subprocess.run(['zig', 'build', '-Doptimize=ReleaseSafe', '-j2'], cwd=application, check=True)
    worker = application / 'zig-out/bin/transit-work-items'
    result = subprocess.check_output([str(application / 'zig-out/bin/work-items'), 'manifest', str(worker)], cwd=target)
    declaration = json.loads(result)
    assert declaration['application'] == 'work-items'
    assert declaration['roles'][0]['artifact']['path'] == str(worker)
    assert {caller['name'] for caller in declaration['callers']} == {'operator', 'writer', 'inspector'}
    print('Zig SDK: isolated application builds and emits its real installation declaration')
