"""Exercise the signed Exchange as a packaged application on either side of replacement."""
import asyncio
from base64 import b64decode
from dataclasses import replace
import json
import os
from pathlib import Path
import struct
import sys

from transit_client.errors import Busy, Closed, IncompatibleNative, TransitError, UncertainOperation
from transit_station import behavior, capture, catalog, grpc, http, replay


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
protocol = original.protocol
connection = binding.actor.connection
if phase in ('attempts', 'followup'):
    with catalog.Client(endpoint, binding.principal, file('seed'), connection, timeout_ms=30000) as client:
        if phase == 'attempts':
            client.create_capture(original)
            client.configure_capture_attempts(original, 2)
        else:
            child = capture.Declaration.restore(file('child').read_text())
            call = proposal['request']['grpc']
            parent = capture.Request(original, json.dumps(call['route']), proposal['trust_digest'],
                                     b64decode(call['metadata']['base64']), b64decode(call['batch']['base64']))
            next_request = replace(parent, declaration=child)
            link = client.followup_capture(parent, 'retry', next_request)
            assert link.root == link.parent != link.child and link.ordinal == 2 and link.policy == 11
            async def recover():
                async with catalog.AsyncClient(endpoint, binding.principal, file('seed'), connection, timeout_ms=30000) as replacement:
                    assert await replacement.followup_capture(parent, 'retry', next_request) == link
            asyncio.run(recover())
elif phase == 'replay':
    observed = json.loads(file('replay').read_text())
    principal = observed['connection']['principal']
    assert principal != binding.principal and observed['capture'] == proposal['capture']
    seed = file('reader-seed')
    with seed.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write('2f' * 32)
    with catalog.Client(endpoint, principal, seed, connection, timeout_ms=30000) as client:
        rejected(lambda: client.open_replay(original.replay('00' * 32)))
        reference = original.replay(observed['chain'])
        with client.open_replay(reference) as reader:
            expected = framed(file('expected').read_bytes())
            fragments = bytearray()
            count = 0
            for ordinal in range(reader.coverage.members):
                part = reader.read()
                assert isinstance(part, replay.Member) and part.ordinal == ordinal and part.protocol == protocol
                if part.kind == 'response_body': fragments.extend(part.data)
                if part.kind == 'response_message': count += 1
                if protocol == 'http' and part.kind == 'request_head':
                    assert b'{{secrets.peer@1}}' in part.data
            terminal = reader.read()
            assert isinstance(terminal, replay.Completion) and terminal.coverage == reader.coverage
            assert reader.completion == terminal
            try: reader.read()
            except Closed: pass
            else: raise AssertionError('Repeated Exchange terminal')
            assert terminal.status == int(file('status').read_text())
            assert count == (len(expected) if protocol == 'grpc' else 0) and fragments == b''.join(expected)
        # A malformed cursor response is terminal for this reader. Reentrant or
        # subsequent operations cannot advance it or disclose a different member.
        attempts = []
        def faulty(action):
            if 'open' in action:
                return {'opened': {'scope': '1', 'coverage': {'members': 1, 'bytes': '1', 'chain': observed['chain']}}}
            if 'next' in action:
                attempts.append(1)
                for nested in (cursor.read, cursor.close):
                    try: nested()
                    except Busy: pass
                    else: raise AssertionError('Concurrent cursor operation admitted')
                return {'member': {'ordinal': 1, 'kind': {'grpc': 'response_body'}, 'bytes': {'base64': 'AA=='}}}
            assert action == {'close': '1'}
            return {'closed': {}}
        with replay.Reader(faulty, reference, 'captured') as cursor:
            try: cursor.read()
            except IncompatibleNative: pass
            else: raise AssertionError('Foreign ordinal accepted')
            try: cursor.read()
            except Closed: pass
            else: raise AssertionError('Cursor advanced after failure')
            assert attempts == [1] and cursor.completion is None

    async def replay_async():
        async with catalog.AsyncClient(endpoint, principal, seed, connection, timeout_ms=30000) as client:
            # Interrupt the await after dispatch. An abandoned open must release
            # its native cursor before another open on this same catalog handle.
            pending = asyncio.create_task(client.open_replay(reference))
            await asyncio.sleep(0)
            pending.cancel()
            try: await pending
            except asyncio.CancelledError: pass
            else: raise AssertionError('Opening wait did not cancel')
            async with await client.open_replay(reference) as interrupted:
                read = asyncio.create_task(interrupted.read())
                await asyncio.sleep(0)
                read.cancel()
                try: await read
                except asyncio.CancelledError: pass
                else: raise AssertionError('Read wait did not cancel')
                try: await interrupted.read()
                except Closed: pass
                else: raise AssertionError('Interrupted read skipped an undisclosed member')
                assert interrupted.completion is None
            async with await client.open_replay(reference) as fresh:
                fragments = bytearray()
                for ordinal in range(fresh.coverage.members):
                    part = await fresh.read()
                    assert isinstance(part, replay.Member) and part.ordinal == ordinal and part.protocol == protocol
                    if part.kind == 'response_body': fragments.extend(part.data)
                result = await fresh.read()
                assert result == terminal and fresh.completion == terminal and fragments == b''.join(expected)
    asyncio.run(replay_async())

else:
    assert phase in ('prepare', 'complete')
    with catalog.Client(endpoint, binding.principal, file('seed'), connection, timeout_ms=30000) as client:
        if phase == 'prepare':
            typed = proposal['request'][protocol]
            route = typed['route']
            if protocol == 'http':
                body = b64decode(typed['body']['base64'], validate=True)
                template = http.HttpRequest(http.HttpMethod.POST, (http.Literal('/committed'),),
                    (http.HttpHeader('Authorization', (http.Literal('Bearer '), http.SecretRef('peer', 1))),))
                prepared = http.prepare_http(connection.scope.resource, int(proposal['capture']['namespace']), template, body,
                                             endpoint_revision=int(route['revision']), reconcile_before_ms=int(proposal['capture']['deadline_ms']))
                data = prepared.body
                assert data == body
            else:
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
                data = prepared.batch
            assert prepared.metadata == b64decode(typed['metadata']['base64'], validate=True)
            request = capture.Request(original, json.dumps(route), proposal['trust_digest'], prepared.metadata, data)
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
            async def repeat_preparation():
                async with catalog.AsyncClient(endpoint, binding.principal, file('seed'), connection, timeout_ms=30000) as other:
                    await other.create_capture(original)
                    for index in range(ordinal + 1):
                        replayed = await other.prepare_capture_member(request, index)
                        assert replayed.ordinal == index and replayed.last == (index == ordinal)
                        assert replayed.declaration == declaration_digest
            asyncio.run(repeat_preparation())
        session = client.bind_behavior(binding)
        def handle(turn):
            if phase == 'prepare':
                if protocol == 'http':
                    for name in (b'one', b'two', b'three', b'four', b'five'):
                        turn.put(name, bytes([255])*1024)
                turn.freeze_request(original)
                turn.journal(b'capture request')
            else:
                outcome = turn.complete_caller(original)
                assert outcome.disposition == 'observed' and outcome.effect > 0 and outcome.attempt > 0
                assert outcome.coverage.members > 0 and outcome.terminal.code == int(file('status').read_text()) + (protocol == 'grpc')
                if protocol == 'http': turn.put(b'http-result', b'observed')
                assert outcome.coverage.chain == json.loads(file('replay').read_text())['chain']
        result = session.step(handle)
        for _ in range(16):
            if result != behavior.Result.RECOVERING: break
            result = session.step(handle)
        assert result == behavior.Result.COMMITTED
