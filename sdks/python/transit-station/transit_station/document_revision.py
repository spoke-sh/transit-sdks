"""Point-in-time reads, replica progress and accepted changes in a catalogued Document."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from transit_client._native import encode
from transit_client.types import integer
from . import catalog_values as v
from . import document_catalog as d
from . import document_collection as c
from . import document_changes as changes


def target(connection: v.Connection, declaration: d.Declaration, partition: int, document: bytes) -> dict[str, Any]:
    basis = declaration.interpretation
    if declaration.retired or basis.object.scope != connection.scope or basis.object.branch != connection.branch:
        raise ValueError('Expected a current Document declaration on this connection')
    ordinal = integer(partition, 'partition', minimum=0, maximum=declaration.policy.partitions - 1)
    return dict(partition=dict(definition=v.DEFINITION, interpretation=d._basis(basis), partition=ordinal),
                document=c._nonzero(document.hex(), 16).hex())


def _check_target(raw: object, connection: v.Connection) -> dict[str, Any]:
    obj = v._object(raw, 'partition document')
    basis, _ = c._partition(obj['partition'])
    if basis.object.scope != connection.scope or basis.object.branch != connection.branch:
        raise ValueError('Foreign Document target')
    c._nonzero(obj['document'], 16)
    return obj


def _request(raw: object, connection: v.Connection, principal: int) -> dict[str, Any]:
    obj = v._object(raw, 'target operation from_revision through_revision expected max_steps max_bytes collection')
    target_value = _check_target(obj['target'], connection)
    original = c._owner(obj['operation'], connection, principal)
    revision = v._decimal(obj['from_revision'])
    if v._decimal(obj['through_revision']) != revision: raise ValueError('Expected a single Document revision')
    if obj['expected'] is not None and v._position(obj['expected']).next_lsn == 0:
        raise ValueError('Expected an accepted Document position')
    c._u32(obj['max_steps'])
    c._u32(obj['max_bytes'])
    if obj['collection'] is not None:
        handle = v._object(obj['collection'], 'owner source')
        if c._owner(handle['owner'], connection, principal) == original: raise ValueError('Duplicate Document operation')
        v._content(handle['source'])
    return target_value


class Acquisition(c._Owned):
    def _validate(self, raw: Any) -> None:
        item = v._object(raw, 'connection request')
        _request(item['request'], *v._connection(item['connection']))


def prepare(connection: v.Connection, principal: int, declaration: d.Declaration, partition: int,
            document: bytes, revision: int, operation: int, max_steps: int, max_bytes: int,
            collection: c.Receipt | None, expected: v.Position | None = None) -> Acquisition:
    selected = target(connection, declaration, partition, document)
    parent = None
    if collection is not None:
        received = collection._checked(connection, principal)['receipt']
        if received['cut']['target'] != selected['partition']: raise ValueError('Foreign Document collection pin')
        parent = c._handle(received)
    identity = dict(scope=connection.scope._wire(), principal=principal, operation=str(v._wide(operation)))
    request = dict(target=selected, operation=identity, from_revision=str(v._wide(revision)), through_revision=str(revision),
                   expected=None if expected is None else expected._wire(), max_steps=max_steps, max_bytes=max_bytes, collection=parent)
    return Acquisition(encode(dict(connection=connection._wire(principal), request=request)).decode())


class Receipt(c._Owned):
    def _validate(self, raw: Any) -> None:
        item = v._object(raw, 'connection receipt')
        receipt = v._object(item['receipt'], 'request cut through_revision source accepted')
        request = receipt['request']
        selected = _request(request, *v._connection(item['connection']))
        cut = c.Cut._cut(receipt['cut'], selected['partition'])
        accepted = v._position(receipt['accepted'])
        revision = v._decimal(receipt['through_revision'])
        if (cut.document.hex() != selected['document'] or revision != v._decimal(request['from_revision']) or
            not cut.retained_from <= revision <= cut.revision or (request['collection'] is not None and revision != cut.revision) or
            (request['expected'] is not None and v._position(request['expected']) != cut.accepted) or
            cut.accepted.partition != accepted.partition or accepted.next_lsn <= cut.accepted.next_lsn):
            raise ValueError('Changed Document revision cut')
        v._content(receipt['source'])

    @property
    def cut(self) -> c.Cut:
        receipt = self._wire()['receipt']
        return c.Cut._cut(receipt['cut'], receipt['request']['target']['partition'])


def acquired(original: Acquisition, raw: object, inspect: bool) -> Receipt | None:
    found = c.result(raw, 'receipt')
    if found is None and inspect: return None
    read = c.result(found, 'read')
    saved = original._wire()
    if read['request'] != saved['request']: raise ValueError('Changed Document revision request')
    return Receipt(encode(dict(connection=saved['connection'], receipt=read)).decode())


class Release(c._Owned):
    def _validate(self, raw: Any) -> None:
        item = v._object(raw, 'connection release')
        connection, principal = v._connection(item['connection'])
        release = v._object(item['release'], 'target operation read')
        _check_target(release['target'], connection)
        handle = v._object(release['read'], 'owner source')
        if c._owner(release['operation'], connection, principal) == c._owner(handle['owner'], connection, principal):
            raise ValueError('Duplicate Document operation')
        v._content(handle['source'])


def prepare_release(receipt: Receipt, operation: int) -> Release:
    item = receipt._wire()
    pin = item['receipt']
    request = pin['request']
    release = dict(target=request['target'], operation=dict(request['operation'], operation=str(v._wide(operation))),
                   read=c._handle(pin))
    return Release(encode(dict(connection=item['connection'], release=release)).decode())


def released(original: Release, raw: object, inspect: bool) -> v.Position | None:
    found = c.result(raw, 'receipt')
    if found is None and inspect: return None
    item = v._object(c.result(found, 'read_release'), 'release accepted')
    if item['release'] != original._wire()['release']: raise ValueError('Changed Document revision release')
    accepted = v._position(item['accepted'])
    if not accepted.next_lsn: raise ValueError('Invalid Document release position')
    return accepted


@dataclass(frozen=True, slots=True)
class AcceptedMutation:
    principal: int
    operation: int
    revision: int
    accepted: v.Position
    lineage: changes.DocumentLineage
    state: v.Content
    unresolved_conflicts: int
    payload: bytes


def accepted_change(pin: Receipt, raw: object) -> AcceptedMutation | c.Cut:
    kind, item = v._variant(c.result(raw, 'accepted_change'))
    saved = pin._wire()
    receipt = saved['receipt']
    selected = receipt['request']['target']
    cut, revision = pin.cut, v._decimal(receipt['through_revision'])
    if kind == 'checkpoint':
        checkpoint = c.Cut._cut(item, selected['partition'])
        if (cut.document != checkpoint.document or checkpoint.revision != revision or
            not 2 <= checkpoint.merge_epoch <= cut.merge_epoch or cut.accepted.partition != checkpoint.accepted.partition or
            checkpoint.accepted.next_lsn > cut.accepted.next_lsn or (revision == cut.revision and cut != checkpoint)):
            raise ValueError('Foreign Document checkpoint')
        return checkpoint
    if kind != 'mutation': raise ValueError('Unknown accepted Document change')
    value = v._object(item, 'receipt payload')
    found = v._object(value['receipt'], 'mutation accepted_revision state unresolved_conflicts accepted')
    work = v._object(found['mutation'], 'target operation lineage operations payload')
    connection, _ = v._connection(saved['connection'])
    target_value = _check_target(work['target'], connection)
    accepted_basis, partition = c._partition(target_value['partition'])
    if (target_value['document'] != selected['document'] or partition != cut.partition or
        accepted_basis.object != cut.interpretation.object or accepted_basis.revision > cut.interpretation.revision or
        (accepted_basis.revision == cut.interpretation.revision and accepted_basis != cut.interpretation)):
        raise ValueError('Foreign accepted Document change')
    identity = v._object(work['operation'], 'scope principal operation')
    principal = integer(identity['principal'], 'accepting principal', minimum=0)
    operation = c._owner(identity, connection, principal)
    state, accepted = v._content(found['state']), v._position(found['accepted'])
    lineage = changes._lineage(work['lineage'])
    integer(work['operations'], 'operations', maximum=65535)
    if (v._decimal(found['accepted_revision']) != revision or lineage.base_revision >= revision or lineage.merge_epoch > cut.merge_epoch or
        accepted.partition != cut.accepted.partition or not 0 < accepted.next_lsn <= cut.accepted.next_lsn or
        (revision == cut.revision and state != cut.state)): raise ValueError('Changed accepted Document change')
    payload = changes._bytes(value['payload'])
    content = v._content(work['payload'])
    if (len(payload) != content.bytes or len(payload) > receipt['request']['max_bytes'] or
        hashlib.sha256(payload).hexdigest() != content.sha256): raise ValueError('Changed accepted Document payload')
    return AcceptedMutation(principal, operation, revision, accepted, lineage, state,
                            integer(found['unresolved_conflicts'], 'conflicts', minimum=0, maximum=65535), payload)


@dataclass(frozen=True, slots=True)
class Predecessor:
    principal: int
    sequence: int
    discarded_through: int


@dataclass(frozen=True, slots=True)
class Resynchronization:
    replica: bytes
    head: c.Head | None
    predecessor: Predecessor | None
    observed: v.Position


def resynchronized(request: dict[str, Any], raw: object) -> Resynchronization:
    found = v._object(c.result(raw, 'resynchronize'), 'target replica head predecessor observed')
    if found['target'] != request['target'] or found['replica'] != request['replica']:
        raise ValueError('Foreign Document replica observation')
    observed = v._position(found['observed'])
    if not observed.next_lsn: raise ValueError('Invalid Document observation')
    head = None if found['head'] is None else c.Head._for_partition(found['head'], found['target']['partition'])
    if head is not None and (head.document.hex() != request['target']['document'] or
        (head.deletion or head.accepted).partition != observed.partition or (head.deletion or head.accepted).next_lsn > observed.next_lsn):
        raise ValueError('Invalid Document replica head')
    predecessor = None
    if found['predecessor'] is not None:
        item = v._object(found['predecessor'], 'target principal replica discarded_through')
        basis, partition = c._partition(item['target']['partition'])
        selected, ordinal = c._partition(request['target']['partition'])
        rep = v._object(item['replica'], 'id epoch sequence preceding_sequence')
        sequence, floor = v._decimal(rep['sequence']), v._decimal(item['discarded_through'], 0)
        if (head is None or head.deleted_revision is not None or partition != ordinal or
            basis.object != selected.object or basis.revision > selected.revision or (basis.revision == selected.revision and basis != selected) or
            item['target']['document'] != request['target']['document'] or rep['id'] != request['replica'] or
            v._decimal(rep['epoch']) != head.merge_epoch or v._decimal(rep['preceding_sequence'], 0) + 1 != sequence or floor > sequence):
            raise ValueError('Invalid Document replica predecessor')
        predecessor = Predecessor(v._decimal(item['principal'], 0), sequence, floor)
    return Resynchronization(c._nonzero(found['replica'], 16), head, predecessor, observed)
