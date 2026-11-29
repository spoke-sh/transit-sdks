"""Recover both accepted validation failures with an installed public SDK."""
import asyncio
from base64 import b64decode
from dataclasses import replace
import json
from pathlib import Path
import sys

from transit_client.errors import TransitError, UncertainOperation
from transit_station import behavior, capture, catalog

phase, endpoint, base = sys.argv[1:]
binding = behavior.Binding.restore(Path(base + '.binding').read_text())
inputs = json.loads(Path(base + '.proposals').read_bytes())
options = (endpoint, binding.principal, Path(base + '.seed'), binding.actor.connection)
requests = []
for protocol, proposal in inputs.items():
    declaration = capture.Declaration.restore(json.dumps(proposal['capture']))
    assert declaration.protocol == protocol
    requests.append(capture.Request(declaration, json.dumps(proposal['route']), None,
        b64decode(proposal['metadata']['base64'], validate=True), b64decode(proposal['data']['base64'], validate=True)))


def verify(request, evidence):
    assert evidence and evidence.diagnostic['cause'] == ('InvalidHttpRequest' if request.declaration.protocol == 'http' else 'InvalidGrpcBatch')
    fields = {fact['field']: fact['value'] for fact in evidence.diagnostic['facts'] if fact is not None}
    assert fields['field_path'] == {'text': 'request.body_bytes' if request.declaration.protocol == 'http' else 'request.batch.bytes'}
    assert fields['supplied_value'] == {'unsigned': '3'}
    assert json.loads(evidence.input) == json.loads(request.declaration.save())['input']


if phase == 'refuse':
    with catalog.Client(*options, timeout_ms=30000) as client:
        for request in requests:
            client.create_capture(request.declaration)
            assert client.preparation_failure(request.declaration) is None
            for _ in range(2):
                try: client.prepare_capture_member(request, 0)
                except capture.PreparationRefused as refusal:
                    verify(request, refusal.failure)
                    assert client.preparation_failure(request.declaration) == refusal.failure
                else: raise AssertionError('Accepted validation failure was lost')
            try: client.prepare_capture_member(replace(request, data=b'changed'), 0)
            except (capture.PreparationRefused, UncertainOperation): raise
            except TransitError: pass
            else: raise AssertionError('A different proposal replaced the original witness')
elif phase == 'complete':
    with catalog.Client(*options, timeout_ms=30000) as client:
        originals = [client.preparation_failure(request.declaration) for request in requests]
        session = client.bind_behavior(binding)
        def handle(turn):
            for request, expected in zip(requests, originals, strict=True):
                actual = turn.complete_preparation(request.declaration)
                verify(request, actual)
                assert expected == actual
            turn.put(b'handled', b'not_dispatched')
        for _ in range(16):
            result = session.step(handle)
            if result != behavior.Result.RECOVERING: break
        assert result == behavior.Result.COMMITTED
elif phase == 'verify':
    async def check():
        async with catalog.AsyncClient(*options, timeout_ms=30000) as client:
            for request in requests:
                verify(request, await client.preparation_failure(request.declaration))
    asyncio.run(check())
else:
    raise ValueError(phase)
