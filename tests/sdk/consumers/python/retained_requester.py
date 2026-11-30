"""Installed process. Input and output contain only the original request or verified result evidence."""
import base64
import json
from pathlib import Path
import sys
from transit_client import ResourceRef
from transit_station import catalog, retained


def main():
    value = json.load(sys.stdin)
    config = value['config']
    resource = config['connection']
    scope = resource['scope']
    connection = catalog.Connection(catalog.Scope(ResourceRef(scope['realm'], scope['resource']), int(scope['catalog'])),
                                    resource['audience'], int(resource['branch']), resource['role'])
    with retained.Client(config['url'], resource['principal'], Path(config['seed']), connection,
                         config['result'], timeout_ms=30000) as client:
        if 'signed' in value:
            reply = client.send(retained.Prepared(value['signed']))
            if isinstance(reply, str):
                return dict(phase=reply)
            cursor = reply.cursor
            return dict(commitments=[member.hex() for member in reply.commitments], arrow=base64.b64encode(reply.arrow).decode(), count=reply.rows,
                        total=None if reply.total is None else str(reply.total),
                        cursor=dict(index=str(cursor.index), rows=str(cursor.rows), previous=cursor.previous.hex(),
                                    done=cursor.done, basis=cursor.basis.hex(), schema=cursor.schema.hex()))
        auth = value['reference']['authority']
        reference = retained.Reference(json.dumps(value['reference']['slot']), int(auth['database']),
                                       int(auth['schema']), int(auth['table']), 'table')
        if value['action'] == 'cancel':
            return dict(signed=client.prepare_cancel(reference).data)
        current = value.get('cursor')
        cursor = retained.Cursor() if current is None else retained.Cursor(
            int(current['index']), int(current['rows']), bytes.fromhex(current['previous']), current['done'],
            bytes.fromhex(current['basis']), bytes.fromhex(current['schema']))
        if second := value['reference'].get('secondary'):
            secondary = retained.Reference(reference.slot, int(second['database']), int(second['schema']),
                                           int(second['table']), 'kv')
            if value['action'] == 'status': return dict(signed=client.prepare_status(reference, secondary).data)
            return dict(signed=client.prepare_read_pair(reference, secondary, cursor).data)
        if value['action'] == 'status': return dict(signed=client.prepare_status(reference).data)
        return dict(signed=client.prepare_read(reference, cursor).data)


print(json.dumps(main()))
