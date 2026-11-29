"""Present deployment files and granted identities as ordinary inputs to the C application."""
from base64 import b64decode
import json
import os
from pathlib import Path


def inputs(phase, base):
    def file(name): return Path(f'{base}.{name}')
    proposal = json.loads(file('proposal').read_text())
    capture = proposal['capture']
    protocol, request = next(iter(proposal['request'].items()))
    route = request['route']
    if phase in ('prepare', 'attempts'):
        file('c-protocol').write_text(protocol)
        if protocol == 'http':
            file('c-body').write_bytes(b64decode(request['body']['base64'], validate=True))
            file('metadata').write_bytes(b64decode(request['metadata']['base64'], validate=True))
        elif protocol == 'grpc':
            assert route['scope']['shape'] == 'unary'
            file('c-method').write_text(route['scope']['method'])
            file('c-descriptor').write_bytes(bytes.fromhex(route['scope']['descriptor_digest']))
        else:
            raise ValueError('Unknown Exchange protocol')
        file('c-declaration').write_text(json.dumps(capture))
        file('c-route').write_text(json.dumps(route))
        file('c-trust').write_bytes(bytes.fromhex(proposal['trust_digest']))
    if phase == 'followup':
        for label, declaration in [('parent', capture), ('child', json.loads(file('child').read_text()))]:
            file('c-' + label + '-request').write_text(json.dumps(dict(proposal, capture=declaration, ordinal=0)))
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
