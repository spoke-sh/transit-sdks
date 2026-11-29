"""Present deployment files and granted identities as ordinary inputs to the C application."""
import json
import os
from pathlib import Path


def inputs(phase, base):
    def file(name): return Path(f'{base}.{name}')
    proposal = json.loads(file('proposal').read_text())
    capture = proposal['capture']
    route = proposal['request']['grpc']['route']
    if phase == 'prepare':
        assert route['scope']['shape'] == 'unary'
        file('c-declaration').write_text(json.dumps(capture))
        file('c-route').write_text(json.dumps(route))
        file('c-method').write_text(route['scope']['method'])
        file('c-descriptor').write_bytes(bytes.fromhex(route['scope']['descriptor_digest']))
        file('c-trust').write_bytes(bytes.fromhex(proposal['trust_digest']))
    reader = 0
    if phase == 'replay':
        reference = json.loads(file('replay').read_text())
        assert reference['capture'] == capture
        file('c-chain').write_bytes(bytes.fromhex(reference['chain']))
        reader = reference['connection']['principal']
        with file('c-reader-seed').open('x') as seed:
            os.fchmod(seed.fileno(), 0o600)
            seed.write('2f' * 32)
    return [str(value) for value in (capture['namespace'], route['revision'], capture['deadline_ms'], reader)]
