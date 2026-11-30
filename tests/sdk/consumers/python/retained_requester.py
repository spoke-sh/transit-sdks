"""Installed process. Input and output contain only the original request or verified result evidence."""
import base64
import json
from pathlib import Path
import sys
from transit_client import ResourceRef
from transit_client.errors import TransitError
from transit_station import catalog, logical, retained


def main():
    value = json.load(sys.stdin)
    config = value['config']
    resource = config['connection']
    scope = resource['scope']
    connection = catalog.Connection(catalog.Scope(ResourceRef(scope['realm'], scope['resource']), int(scope['catalog'])),
                                    resource['audience'], int(resource['branch']), resource['role'])
    with retained.Client(config['url'], resource['principal'], Path(config['seed']), connection,
                         config['result'], timeout_ms=30000) as client:
        if value.get('action') == 'prepare_select':
            operations = retained.SelectOperations(**{k: int(v) for k, v in value['operations'].items()})
            work = client.prepare_select(json.dumps(value['queue']), json.dumps(value['source']), value['sql'],
                                         tuple(logical.Atom('boolean', v) for v in value['parameters']), operations)
            ref = work.reference
            return dict(saved=work.saved, reference=dict(slot=json.loads(ref.slot), kind=ref.kind, authority=dict(
                database=str(ref.database), schema=str(ref.schema), table=str(ref.object_id))))
        if 'signed' in value:
            try:
                reply = client.send(retained.Prepared(value['signed']))
            except TransitError as error:
                if value.get('awaiting_job') and error.code in ('QueryNotFound', 'NotFound'):
                    return dict(pending=True)
                raise
            if isinstance(reply, str):
                return dict(phase=reply)
            cursor = reply.cursor
            return dict(commitments=[member.hex() for member in reply.commitments], arrow=base64.b64encode(reply.arrow).decode(), count=reply.rows,
                        total=None if reply.total is None else str(reply.total),
                        cursor=dict(index=str(cursor.index), rows=str(cursor.rows), previous=cursor.previous.hex(),
                                    done=cursor.done, basis=cursor.basis.hex(), schema=cursor.schema.hex()))
        auth = value['reference']['authority']
        reference = retained.Reference(json.dumps(value['reference']['slot']), int(auth['database']),
                                       int(auth['schema']), int(auth['table']), value['reference'].get('kind', 'table'))
        if value['action'] == 'publish_select':
            receipt = client.publish_select(retained.SelectPublication(value['saved'], reference))
            return dict(operation=str(receipt.operation), first=str(receipt.first), next=str(receipt.next),
                        accepted=dict(partition=str(receipt.accepted.partition), next_lsn=str(receipt.accepted.next_lsn)))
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
