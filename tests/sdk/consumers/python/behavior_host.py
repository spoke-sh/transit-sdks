"""An installed application retained across a real process and authority replacement."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import threading

from transit_client.errors import Busy, TransitError, TurnExpired, UncertainOperation
from transit_station import behavior, catalog, logical_values as logical

case, endpoint, seed, original = sys.argv[1:]
assert 'site-packages' in str(Path(behavior.__file__).resolve())
binding = behavior.Binding.restore(Path(original).read_text())
assert behavior.Binding.restore(binding.save()) == binding
actor = binding.actor
expected = bytes([255])*1024 if case == 'large' else bytes((i*31+7)%256 for i in range(128))
handled = []
def handle(turn):
    handled.append(turn)
    for settle in (turn.finish, turn.fail):
        try: settle()
        except Busy: pass
        else: raise AssertionError('Handler settled its own turn')
    with ThreadPoolExecutor(max_workers=1) as pool:
        for operation in (lambda: turn.put(b'detached', expected), turn.finish):
            try: pool.submit(operation).result(timeout=5)
            except Busy: pass
            else: raise AssertionError('Another thread modified the live callback')
    assert turn.get(b'detached') is None
    assert turn.input.queue == actor.inbox and turn.input.kind == 'cast' and turn.input.body == expected
    assert turn.get(b'value') is None
    for key in ((b'value', b'two', b'three', b'four', b'five', b'six') if case == 'large' else (b'value',)):
        turn.put(key, expected)
    assert turn.get(b'value') == expected
    if case == 'dispatch': os._exit(86)
    field = logical.Field('id', logical.ScalarType('int64'), False, False)
    atom = logical.Atom('signed', 42)
    key = ((field, logical.Present(atom)),)
    assert turn.read_table(key) is None
    turn.table(f'INSERT INTO {actor.table_name} (id) VALUES ($1)', ((field.type, atom),))
    assert turn.read_table(key) == key
    if case in ('decision', 'exception'):
        for byte in (13, 14):
            identity = bytes([byte]) * 16
            assert turn.document_head(identity) is None
            change = behavior.CausalChange(bytes([42])*16, 1, (behavior.MapEdit('status', behavior.DocumentScalar('string', 'handled')),))
            turn.change_document(identity, 1, 0, change)
            head = turn.document_head(identity)
            assert head.document == identity and head.revision == 1 and head.deleted_revision is None
            if byte == 14:
                turn.delete_document(head)
                assert turn.document_head(identity).deleted_revision == 2
    turn.journal(b'handled')
    turn.emit(expected)

    if case in ('exception', 'stop'):
        raise callback_failure
    if case == 'poison':
        try: turn.get(bytes(1025))
        except TransitError as error: assert error.code == 'TablePayloadTooLarge', error
        else: raise AssertionError('Oversized key accepted')



async def cancel_step():
    client = catalog.AsyncClient(endpoint, binding.principal, Path(seed), actor.connection, timeout_ms=30000)
    entered, release = threading.Event(), threading.Event()

    def suspended(turn):
        handle(turn)
        entered.set()
        assert release.wait(30), 'Awaiting task did not release the callback'

    try:
        session = await client.bind_behavior(binding)
        assert await session.last_step() is None
        assert await client.bind_behavior(binding) is session
        for _ in range(16):
            step = asyncio.create_task(session.step(suspended))
            while not entered.is_set() and not step.done():
                await asyncio.sleep(.005)
            if entered.is_set(): break
            assert await step is behavior.Result.RECOVERING
        assert entered.is_set()
        try: await session.step(suspended)
        except Busy: pass
        else: raise AssertionError('Overlapping callback was admitted')
        step.cancel()
        try: await step
        except asyncio.CancelledError: pass
        else: raise AssertionError('Step wait ignored cancellation')
        closing = asyncio.create_task(client.close())
        for _ in range(8):
            await asyncio.sleep(.01)
            assert not closing.done(), 'Client returned before the callback finished'
        release.set()
        await closing
        assert await session.last_step() is behavior.Result.COMMITTED and len(handled) == 1
        try: handled[0].get(b'value')
        except TurnExpired: pass
        else: raise AssertionError('Closed callback retained a live turn')
    finally:
        release.set()
        await client.close()

if case == 'small':
    asyncio.run(cancel_step())
    sys.exit(0)
with catalog.Client(endpoint, binding.principal, Path(seed), actor.connection, timeout_ms=10000) as client:
    session = client.bind_behavior(binding)
    assert session.inspect().completed == 0
    callback_failure = RuntimeError('deliberate callback failure')
    result = behavior.Result.RECOVERING
    try:
        for _ in range(16):
            if result != behavior.Result.RECOVERING: break
            result = session.step(handle, 'stop' if case == 'stop' else 'block_input')
    except UncertainOperation as uncertain:
        assert case == 'stop' and json.loads(uncertain.recovery) == dict(
            binding=json.loads(binding.save()), claim_turn=str(handled[0].input.claim_turn))
    except RuntimeError as error:
        assert case in ('exception', 'stop') and error is callback_failure
    progress = session.inspect()
    assert len(handled) == 1
    if case in ('exception', 'stop', 'poison'):
        assert progress.completed == 0
        if case == 'stop': assert progress.pending is not None
        else: assert progress.blocked
        if case == 'poison': assert result == behavior.Result.BLOCKED
    else:
        assert result == behavior.Result.COMMITTED and progress.completed == 1
    if case == 'large':
        first = session.release_input(handled[0].input.claim_turn)
        assert session.release_input(handled[0].input.claim_turn) == first
    try: handled[0].put(b'late', expected)
    except TurnExpired: pass
    else: raise AssertionError('Expired callback accepted a write')
