"""Keep SDK publication local and gated on every consumer and architecture."""
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]


def workflow(name):
    return yaml.safe_load((ROOT / f'.github/workflows/{name}.yml').read_text())


nightly = workflow('nightly')
assert nightly[True]['schedule']
assert nightly['jobs']['release']['uses'] == './.github/workflows/release.yml'
assert nightly['jobs']['release']['with'] == {'channel': 'nightly', 'publish': True}
assert "github.ref == 'refs/heads/main'" in nightly['jobs']['release']['if']
distribution = workflow('release')
assert set(distribution[True]) == {'push', 'pull_request', 'workflow_dispatch', 'workflow_call'}
assert distribution['permissions']['contents'] == 'read'
release = distribution['jobs']
assert release['qualification']['uses'] == './.github/workflows/ci.yml'
assert set(release['publish']['needs']) == {'prepare', 'qualification', 'assemble'}
assert set(release['assemble']['needs']) == {'prepare', 'sdk-build', 'sdk-loaders', 'sdk-consumers', 'sdk-zig'}
condition = release['publish']['if']
assert "github.event_name == 'push'" in condition and "startsWith(github.ref, 'refs/tags/v')" in condition
assert "inputs.publish == true" in condition and "github.ref == 'refs/heads/main'" in condition
assert 'always()' not in condition
assert {name for name, job in release.items() if job.get('permissions', {}).get('contents') == 'write'} == {'publish'}
assert 'runtime-run' not in (ROOT / '.github/actions/download-artifact/action.yml').read_text()
for name, job in release.items():
    assert not job.get('continue-on-error') and not any(s.get('continue-on-error') for s in job.get('steps', ()))
    assert all('runtime-run' not in s.get('with', {}) for s in job.get('steps', ()))
systems = {('x86_64', 'ubuntu-24.04'), ('aarch64', 'ubuntu-24.04-arm')}
languages = {'python', 'node', 'rust', 'go', 'ruby', 'c', 'java', 'dotnet', 'beam'}
for name in ('runtime', 'sdk-build', 'sdk-loaders', 'sdk-consumers', 'sdk-zig'):
    job = release[name]
    matrix = job['strategy']['matrix']
    assert job['strategy']['fail-fast'] is False, name
    assert {(p['architecture'], p['runner']) for p in matrix['include']} == systems, name
    names = {s.get('with', {}).get('name') for s in job['steps']}
    assert 'release-identity' in names
    if name in ('sdk-zig', 'sdk-consumers'):
        assert set(job['needs']) == {'prepare', 'sdk-build', 'runtime'}
        assert 'test-runtime-${{ matrix.architecture }}' in names
    if name == 'sdk-consumers':
        assert set(matrix['language']) == languages
assert release['sdk-loaders']['needs'] == 'sdk-build'
fixture = next(step for step in release['runtime']['steps'] if 'zig build test-operation-fixture' in step.get('run', ''))
assert fixture['working-directory'] == 'upstream' and '#release-checks' in fixture['run']
assert 'linux-musl' in fixture['run'] and 'readelf' in fixture['run']
qualification = workflow('ci')['jobs']
matrix = qualification['native']['strategy']['matrix']
assert set(matrix['optimize']) == {'Debug', 'ReleaseSafe'} and set(matrix['family']) == {'clients', 'authority'}
assert qualification['installed']['needs'] == 'native'
assert set(qualification['installed']['strategy']['matrix']['lane']) == {
    'checks', 'sdks-conformance', 'sdks-scripting', 'sdks-systems', 'sdks-managed'}
print('Verified SDK-only publication, two architectures, nine installed families, loaders, Zig and qualification lanes.')
