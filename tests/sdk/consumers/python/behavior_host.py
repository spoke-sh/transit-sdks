"""An installed application retained across a real process and authority replacement."""
import os
from pathlib import Path
import sys

from transit_client.errors import TurnExpired
from transit_station import behavior, catalog, logical_values as logical

case, endpoint, seed, original = sys.argv[1:]
assert 'site-packages' in str(Path(behavior.__file__).resolve())
binding = behavior.Binding.restore(Path(original).read_text())
assert behavior.Binding.restore(binding.save()) == binding
actor = binding.actor
expected = bytes([255])*1024 if case == 'large' else bytes((i*31+7)%256 for i in range(128))
handled = []
with catalog.Client(endpoint, binding.principal, Path(seed), actor.connection, timeout_ms=10000) as client:
    session = client.bind_behavior(binding)
    assert session.inspect().completed == 0
    def handle(turn):
        handled.append(turn)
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
        turn.journal(b'handled')
        turn.emit(expected)

    result = session.step(handle)
    for _ in range(16):
        if result != behavior.Result.RECOVERING: break
        result = session.step(handle)
    assert result == behavior.Result.COMMITTED and len(handled) == 1
    assert session.inspect().completed == 1
    if case == 'large':
        first = session.release_input(handled[0].input.claim_turn)
        assert session.release_input(handled[0].input.claim_turn) == first
    try: handled[0].put(b'late', expected)
    except TurnExpired: pass
    else: raise AssertionError('Expired callback accepted a write')
