"""Independent wire fixtures and declared Table callback semantics for the Python example."""
from sdk.paths import ROOT
import json
import struct
import sys
from types import SimpleNamespace
from unittest.mock import Mock


def fixtures():
    u64 = lambda n: struct.pack('<Q', n)
    query = lambda tag: b'TSQ\x01' + bytes([tag])
    insert = query(2) + struct.pack('<q', -(2**63)) + b'\0'
    meta = lambda h, t, r: b'TQM\x01' + u64(h) + u64(t) + bytes([r])
    work = lambda n, command: b'TQW\x01' + u64(n) + command
    outcome = lambda state, a, c, m, d, r: b'TQO\x01' + bytes([state]) + u64(a) + u64(c) + u64(m) + u64(d) + bytes([r])
    valid = [
        ('queue', meta(0, 0, 0)), ('queue', meta(1, 43, 1)), ('queue', meta(2**64-1, 1, 0)),
        ('work', work(0, query(1))), ('work', work(43, insert)),
        ('work', work(0, query(2) + struct.pack('<q', 2**63-1) + b'\1' + struct.pack('<q', -(2**63)))),
        ('work', work(0, query(7) + struct.pack('<q', -(2**63)) + b'\1' + struct.pack('<q', 17))),
        ('work', work(0, query(8) + struct.pack('<q', 2**63-1))),
        ('outcome', outcome(0, 1, 5, 0, 0, 0)), ('outcome', outcome(1, 9, 13, 2**64-1, 2**64-1, 0)),
        ('outcome', outcome(2, 9, 13, 0, 0, 1)), ('outcome', outcome(3, 9, 13, 0, 0, 0))]
    invalid = [
        ('queue', meta(0, 1, 0)), ('queue', meta(2, 1, 0)), ('queue', meta(2**64-1, 1, 1)),
        ('queue', meta(1, 2**53, 0)), ('queue', meta(0, 0, 2)),
        ('work', work(0, query(3))), ('work', work(0, query(5))), ('work', work(2**53, query(1))),
        ('outcome', outcome(4, 1, 5, 0, 0, 0)), ('outcome', outcome(1, 0, 5, 1, 1, 0)),
        ('outcome', outcome(1, 5, 4, 1, 1, 0)), ('outcome', outcome(1, 1, 5, 1, 2, 0)),
        ('outcome', outcome(0, 1, 5, 1, 1, 0)), ('outcome', outcome(1, 1, 5, 1, 1, 1)),
        ('outcome', outcome(2, 1, 5, 0, 0, 0)), ('outcome', outcome(2, 1, 5, 0, 0, 8))]
    for kind, value in valid:
        invalid.extend([(kind, value[:-1]), (kind, value+b'\0'), (kind, value[:3]+b'\2'+value[4:])])
    return {'version': 1, 'owner': 'examples/station-sdk/TABLES.md',
            'valid': [dict(codec=k, hex=b.hex()) for k, b in valid],
            'invalid': [dict(codec=k, hex=b.hex()) for k, b in invalid]}


def codecs():
    from transit_sdk_examples import table_work as w, codecs as messages
    value = fixtures()
    assert json.loads((ROOT/'tests/sdk/sdk-table-work-v1.json').read_text()) == value
    for case in value['valid']:
        codec = getattr(w, case['codec'] + '_codec'); data = bytes.fromhex(case['hex'])
        assert codec.encode(codec.decode(data)) == data
    for case in value['invalid']:
        try: getattr(w, case['codec'] + '_codec').decode(bytes.fromhex(case['hex']))
        except ValueError: pass
        else: raise AssertionError(case)
    message_cases = json.loads((ROOT/'tests/sdk/sdk-codecs-v1.json').read_text())
    for case in message_cases['valid']:
        codec = getattr(messages, case['codec']); data = bytes.fromhex(case['hex'])
        decoded = codec.decode(data); assert codec.encode(decoded) == data
        if case['codec'] != 'u64': assert type(decoded).__name__ == case['variant']
    for case in message_cases['invalid']:
        try: getattr(messages, case['codec']).decode(bytes.fromhex(case['hex']))
        except ValueError: pass
        else: raise AssertionError(case)
    return len(value['valid']), len(value['invalid']), len(message_cases['valid']) + len(message_cases['invalid'])


def check_table_handler():
    from transit_client.errors import HandlerError
    from transit_sdk_examples import codecs as codec
    from transit_sdk_examples.query import TableService
    from transit_station import logical_values as logical

    service = TableService(SimpleNamespace(actor=SimpleNamespace(table_name='client"table')))
    signed = logical.ScalarType('int64')
    def scalar(value):
        return signed, logical.Atom('signed', value)

    maximum, minimum = 2**63 - 1, -2**63
    cases = [
        (codec.Insert(minimum, maximum), 'INSERT INTO "client""table" (id, value) VALUES ($1, $2)', (scalar(minimum), scalar(maximum))),
        (codec.Update(maximum, None), 'UPDATE "client""table" SET value = $2 WHERE id = $1', (scalar(maximum), None)),
        (codec.Delete(minimum), 'DELETE FROM "client""table" WHERE id = $1', (scalar(minimum),)),
    ]
    for command, sql, parameters in cases:
        turn = Mock(spec=['input', 'table'])
        turn.input = SimpleNamespace(kind='cast', body=codec.query_service_codec.encode(command))
        service.handle(turn)
        turn.table.assert_called_once_with(sql, parameters)
    for kind, body in [('call', cases[0][0]), ('cast', codec.Rows())]:
        turn = Mock(spec=['input', 'table'])
        turn.input = SimpleNamespace(kind=kind, body=codec.query_service_codec.encode(body))
        try:
            service.handle(turn)
        except HandlerError:
            pass
        else:
            raise AssertionError('Table callback accepted a non-mutation')
        turn.table.assert_not_called()


if __name__ == '__main__':
    if '--write' in sys.argv:
        (ROOT/'tests/sdk/sdk-table-work-v1.json').write_text(json.dumps(fixtures(), indent=2)+'\n')
    else:
        positive, rejected, message_cases = codecs()
        check_table_handler()
        print(f'Example Table values: {positive} codec cases, {rejected} rejections and {message_cases} application messages. Declared Table callback parameters verified.')
