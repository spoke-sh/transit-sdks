"""Qualify typed Table work on a borrowed transactional Station callback."""
import copy

from transit_client import ResourceRef
from transit_client.errors import TurnExpired
from transit_station import behavior, catalog, logical_values as logical


def rejects(kind, operation):
    try:
        operation()
    except kind:
        return
    raise AssertionError(f'Expected {kind.__name__}')


scope = catalog.Scope(ResourceRef(1, 2), 3)
connection = catalog.Connection(scope, 4)
def definition(i):
    return catalog.Interpretation(catalog.ObjectIdentity(scope, 1, i), 1, 'ab' * 32)

actor = behavior.Declaration(connection, 5, 1, 6, 7, 'ec'*32, definition(1), definition(2), definition(3),
                             'items', *(behavior.Partition(definition(i), 0) for i in (4, 5, 6)), 30000,
                             behavior.TurnLimits(), behavior.TransactionLimits(65536, 131072, 6, 32, 1), 'envelope')
binding = behavior.Binding.restore(behavior.Binding(actor, 5, 1).save())
event = dict(scope=dict(handle='ac'*16, declaration='cd'*32, principal='5', generation='1', turn='2'),
             claim_turn='1', source=dict(target=actor.inbox._wire(), operation=dict(scope=scope._wire(), principal=5, operation='9'), ordinal=0),
             kind='cast', correlation='0', origin=None, input=dict(base64='YWJj'))
maximum = 2**63-1
signed = logical.ScalarType('int64')
key = ((logical.Field('id', signed, False, False), logical.Present(logical.Atom('signed', maximum))),)
tags = logical.Field('tags', logical.ListType(logical.Element(logical.ScalarType('binary'), True)))
contents = logical.Present(logical.SequenceValue('list', (logical.Null(), logical.Present(logical.Atom('binary', b'\0\xff')))))
row = [dict(field=logical.field_wire(f), cell=logical.cell_wire(cell)) for f, cell in (*key, (tags, contents))]
calls = []
reply = None

def dispatch(action):
    calls.append(copy.deepcopy(action))
    if 'finish' in action:
        return {'result': 'committed'}
    assert action['apply']['scope'] == event['scope']
    return {'row': reply} if 'read_table' in action['apply']['work'] else {'done': {}}

turn = behavior.Turn(dispatch, binding, event)
assert turn.read_table(key) is None
reply = copy.deepcopy(row)
owned = turn.read_table(key)
reply.clear()
assert owned == (*key, (tags, contents))
sql = 'UPDATE items SET amount = $1, optional = $2 WHERE id = $3'
decimal = logical.DecimalType(38, 2)
turn.table(sql, ((decimal, logical.Atom('decimal', 10**30)), None, (signed, logical.Atom('signed', maximum))))
assert calls[-1]['apply']['work']['table'] == dict(sql=sql, parameters=[
    dict(type=logical.type_wire(decimal), atom=dict(decimal=str(10**30))), None,
    dict(type=dict(int64={}), atom=dict(signed=str(maximum)))])
turn.table('SELECT $1', (None,)*128)
count = len(calls)
rejects(ValueError, lambda: turn.table(sql, (None,)*129))
rejects(ValueError, lambda: turn.read_table(key*129))
rejects(ValueError, lambda: turn.read_table(()))
assert len(calls) == count
for reply in (row * 65, [dict(row[0], extra=True)], [dict(field={}, cell={})]):
    rejects(ValueError, lambda: turn.read_table(key))
assert turn.finish() is behavior.Result.COMMITTED
rejects(TurnExpired, lambda: turn.read_table(key))
print('Scoped Table parameters, nullable nested rows, full-width scalars, budgets and expiry passed.')
