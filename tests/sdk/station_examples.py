"""Replace installed application processes and verify their ordinary database state."""
import json
import os
from pathlib import Path
import subprocess
import sys

from sdk.direct_sdk_catalog import install_c
from sdk.paths import ROOT
from storage.tables.direct_table_service import run


def exercise(packages, caller, profile, url, restart):
    root = profile.parent / 'installed-examples'
    env, prefix = install_c(packages, root, examples=True)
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

    def consume(language, role):
        peer = {'requester': 'service', 'service': 'requester', 'table': 'table'}[role]
        seed = root / ('service.seed' if role == 'service' else 'requester.seed')
        subprocess.run([prefix / 'bin' / f'transit-{language}-counter', url, role, seed,
                        fixture(role), fixture(peer), '1'], env=env, cwd=root, check=True, timeout=180)

    # Replace both hosts between creating a wait and observing its authenticated reply.
    consume('c', 'service')
    consume('cpp', 'requester')
    restart()
    consume('cpp', 'service')
    restart()
    consume('c', 'requester')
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
    consume('c', 'table')
    restart()
    observe(1, [dict(id=maximum, value=minimum)])
    consume('cpp', 'table')
    restart()
    observe(2, [dict(id=maximum, value=None)])
    consume('c', 'table')
    restart()
    observe(3, [])
    assert all(fixture(role).read_bytes() == saved for role, saved in original.items())
    print('Installed C and C++ examples completed 7 signed turns across replacements, including a foreign reply and nullable Table update.')


if __name__ == '__main__':
    node, caller, packages = (str(Path(v).resolve(strict=True)) for v in sys.argv[1:])
    run(node, caller, 'station-transaction', station_case=lambda *args: exercise(packages, *args))
