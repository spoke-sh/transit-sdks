"""Exercise the signed Exchange as a packaged application on either side of replacement."""
from base64 import b64decode
from dataclasses import replace
import json
import os
from pathlib import Path
import struct
import sys

from transit_client.errors import TransitError, UncertainOperation
from transit_station import behavior, capture, catalog, grpc, replay


phase, endpoint, base = sys.argv[1:]


def file(suffix):
    return Path(f'{base}.{suffix}')


def framed(data):
    result = []
    while data:
        size, = struct.unpack_from('<I', data)
        assert size <= len(data) - 4
        result.append(data[4:4 + size])
        data = data[4 + size:]
    return tuple(result)


def rejected(operation):
    try: operation()
    except UncertainOperation: raise
    except TransitError: return
    raise AssertionError('Changed capture basis was accepted')


assert 'site-packages' in str(Path(capture.__file__).resolve())
binding = behavior.Binding.restore(file('binding').read_text())
proposal = json.loads(file('proposal').read_text())
original = capture.Declaration.restore(json.dumps(proposal['capture']))
connection = binding.actor.connection
if phase == 'replay':
    observed = json.loads(file('replay').read_text())
    principal = observed['connection']['principal']
    assert principal != binding.principal and observed['capture'] == proposal['capture']
    seed = file('reader-seed')
    with seed.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write('2f' * 32)
    with catalog.Client(endpoint, principal, seed, connection) as client:
        rejected(lambda: client.open_replay(original.replay('00' * 32)))
        with client.open_replay(original.replay(observed['chain'])) as reader:
            expected = framed(file('expected').read_bytes())
            fragments = bytearray()
            count = 0
            for ordinal in range(reader.coverage.members):
                part = reader.read()
                assert isinstance(part, replay.Member) and part.ordinal == ordinal and part.protocol == 'grpc'
                if part.kind == 'response_body': fragments.extend(part.data)
                if part.kind == 'response_message': count += 1
            terminal = reader.read()
            assert isinstance(terminal, replay.Completion) and terminal.coverage == reader.coverage
            assert terminal.status == int(file('status').read_text())
            assert count == len(expected) and fragments == b''.join(expected)
else:
    assert phase in ('prepare', 'complete')
    with catalog.Client(endpoint, binding.principal, file('seed'), connection) as client:
        if phase == 'prepare':
            typed = proposal['request']['grpc']
            route = typed['route']
            method = grpc.GrpcMethod(route['scope']['method'], grpc.GrpcShape(route['scope']['shape']),
                                     bytes.fromhex(route['scope']['descriptor_digest']))
            headers = (grpc.GrpcMetadata('authorization', grpc.GrpcSecretRef('peer', 1)),
                       grpc.GrpcMetadata('x-original-bin', bytes([0, 255, 128])))
            batch = b64decode(typed['batch']['base64'], validate=True)
            assert batch[:4] == b'GRB1'
            messages = framed(batch[8:])
            assert int.from_bytes(batch[4:8], 'little') == len(messages)
            prepared = grpc.prepare_grpc(connection.scope.resource, int(proposal['capture']['namespace']),
                                         grpc.GrpcRequest(method, headers), messages,
                                         endpoint_revision=int(route['revision']),
                                         reconcile_before_ms=int(proposal['capture']['deadline_ms']))
            assert prepared.batch == batch and prepared.metadata == b64decode(typed['metadata']['base64'], validate=True)
            request = capture.Request(original, json.dumps(route), proposal['trust_digest'], prepared.metadata, prepared.batch)
            client.create_capture(original)
            rejected(lambda: client.prepare_capture_member(replace(request, trust_digest='00' * 32), 0))
            declaration_digest = None
            for ordinal in range(original.max_members):
                receipt = client.prepare_capture_member(request, ordinal)
                assert client.prepare_capture_member(request, ordinal) == receipt
                if declaration_digest is None: declaration_digest = receipt.declaration
                assert receipt.declaration == declaration_digest
                if receipt.last: break
            else: raise AssertionError('Incomplete Exchange preparation')
        session = client.bind_behavior(binding)
        def handle(turn):
            if phase == 'prepare':
                turn.freeze_request(original)
                turn.journal(b'capture request')
            else:
                outcome = turn.complete_caller(original)
                assert outcome.disposition == 'observed' and outcome.effect > 0 and outcome.attempt > 0
                assert outcome.coverage.members > 0 and outcome.terminal.code == int(file('status').read_text()) + 1
                assert outcome.coverage.chain == json.loads(file('replay').read_text())['chain']
        result = session.step(handle)
        for _ in range(16):
            if result != behavior.Result.RECOVERING: break
            result = session.step(handle)
        assert result == behavior.Result.COMMITTED
