"""Keep installed language and architecture checks in the callable SDK workflows."""
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
release = yaml.safe_load((ROOT / '.github/workflows/release.yml').read_text())['jobs']
assert set(release) == {'sdk-build', 'sdk-loaders', 'sdk-consumers', 'sdk-zig'}
systems = {('x86_64', 'ubuntu-24.04'), ('aarch64', 'ubuntu-24.04-arm')}
languages = {'python', 'node', 'rust', 'go', 'ruby', 'c', 'java', 'dotnet', 'beam'}
for name, job in release.items():
    matrix = job['strategy']['matrix']
    assert job['strategy']['fail-fast'] is False, name
    assert {(p['architecture'], p['runner']) for p in matrix['include']} == systems, name
    assert not job.get('continue-on-error') and not any(s.get('continue-on-error') for s in job['steps'])
    if name != 'sdk-build':
        assert job['needs'] == 'sdk-build'
    names = {s.get('with', {}).get('name') for s in job['steps']}
    if name in ('sdk-zig', 'sdk-consumers'):
        assert {'release-identity', 'runtime-${{ matrix.artifact }}', 'operation-fixture-${{ matrix.artifact }}'} <= names
    if name == 'sdk-consumers':
        assert set(matrix['language']) == languages
qualification = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs']
matrix = qualification['native']['strategy']['matrix']
assert set(matrix['optimize']) == {'Debug', 'ReleaseSafe'} and set(matrix['family']) == {'clients', 'authority'}
assert qualification['installed']['needs'] == 'native'
assert set(qualification['installed']['strategy']['matrix']['lane']) == {
    'checks', 'sdks-conformance', 'sdks-scripting', 'sdks-systems', 'sdks-managed'}
print('Verified both release architectures, nine installed families, loader and Zig jobs, and the five development lanes.')
