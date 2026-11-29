"""Replace installed application processes and verify their ordinary database state."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from sdk.direct_sdk_catalog import install_c, install_java
from sdk.paths import ROOT
from storage.tables.direct_table_service import run


def exercise(packages, caller, profile, url, restart, *, language):
    root = profile.parent / 'installed-examples'
    if language == 'java':
        env, java = install_java(packages, root, examples=True)
        first = replacement = [*java, 'io.transit.examples.CounterMain']
    else:
        env, prefix = install_c(packages, root, examples=True)
        first = [prefix / 'bin/transit-c-counter']
        replacement = [prefix / 'bin/transit-cpp-counter']
    vectors = json.loads((ROOT / 'tests/sdk/sdk-codecs-v1.json').read_bytes())['valid']
    maximum = 2**63 - 1
    minimum = -2**63
    amount = 2**53 + 1

    def fixture(name):
        return Path(f'{profile}.example-{name}')

    def vector(variant, **fields):
        matches = [v for v in vectors if v['variant'] == variant and all(v.get(k) == arg for k, arg in fields.items())]
        assert len(matches) == 1, (variant, fields)
        return bytes.fromhex(matches[0]['hex'])

    fixture('add').write_bytes(vector('Add', value=str(amount)))
    fixture('start').write_bytes(next(bytes.fromhex(v['hex']) for v in vectors if v['variant'] == 'Start' and v['codec'] == 'counter'))
    fixture('insert').write_bytes(vector('Insert', key=str(maximum)))
    # Update the inserted key to SQL NULL using the published application format.
    fixture('update').write_bytes(vector('Update', key='0')[:5] + maximum.to_bytes(8, 'little', signed=True) + bytes([0]))
    fixture('delete').write_bytes(vector('Delete', key=str(maximum)))
    for name, byte in (('service', '7a'), ('requester', '1d')):
        with (root / (name + '.seed')).open('x') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(byte * 32)

    def phase(name):
        subprocess.run([caller, url, 'station-transaction-examples-' + name, profile], check=True, timeout=180)

    phase('setup')
    original = {role: fixture(role).read_bytes() for role in ('service', 'requester', 'table')}

    def consume(command, role):
        peer = {'requester': 'service', 'service': 'requester', 'table': 'table'}[role]
        seed = root / ('service.seed' if role == 'service' else 'requester.seed')
        subprocess.run([*command, url, role, seed,
                        fixture(role), fixture(peer), '1'], env=env, cwd=root, check=True, timeout=180)

    # Replace both hosts between creating a wait and observing its authenticated reply.
    consume(first, 'service')
    consume(replacement, 'requester')
    restart()
    consume(replacement, 'service')
    restart()
    consume(first, 'requester')
    total = vector('U64', value=str(amount)).hex()
    request = None

    def observe(table_turns, rows):
        nonlocal request
        phase('observe')
        state = json.loads(fixture('observation').read_bytes())
        assert state['completed'] == [2, 2, table_turns] and state['rows'] == rows, state
        assert state['total'] == total and state['observed'] == total, state
        saved = bytes.fromhex(state['request'])
        assert len(saved) == 12 and saved[:4] == b'TSU\x01' and int.from_bytes(saved[4:], 'little') != 0
        if request is not None:
            assert request == saved
        request = saved

    observe(0, [])
    consume(first, 'table')
    restart()
    observe(1, [dict(id=maximum, value=minimum)])
    consume(replacement, 'table')
    restart()
    observe(2, [dict(id=maximum, value=None)])
    consume(first, 'table')
    restart()
    observe(3, [])
    assert all(fixture(role).read_bytes() == saved for role, saved in original.items())
    print(f'Installed {language} examples completed 7 signed turns across replacements, including a foreign reply and nullable Table update.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('node', type=Path)
    parser.add_argument('caller', type=Path)
    parser.add_argument('packages', type=Path)
    parser.add_argument('--language', choices=('c/c++', 'java'), default='c/c++')
    args = parser.parse_args()
    run(str(args.node.resolve(strict=True)), str(args.caller.resolve(strict=True)), 'station-transaction',
        station_case=lambda *fixture: exercise(args.packages.resolve(strict=True), *fixture, language=args.language))
