"""Retain, page and release the membership of one declared Document partition."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Self

from transit_client._native import encode
from transit_client.types import integer

from . import catalog_values as v
from . import document_catalog as d


class Recovering(Exception):
    """The partition reported bounded recovery progress. Repeat the original request."""
    def __init__(self, position: v.Position, examined: int):
        self.position, self.examined = position, examined
        super().__init__('Document partition recovery in progress')


def result(value: object, tag: str) -> Any:
    kind, item = v._variant(value)
    if kind == 'recovering':
        progress = v._object(item, 'examined position complete')
        position = v._position(progress['position'])
        if progress['complete'] is not False or not position.next_lsn:
            raise ValueError('Invalid Document partition recovery')
        raise Recovering(position, integer(progress['examined'], 'examined', minimum=0, maximum=64))
    if kind != tag: raise ValueError('Unexpected Document partition result')
    return item


def _nonzero(value: object, size: int) -> bytes:
    raw = v._hex(value, size, True)
    if not any(raw): raise ValueError('Expected a nonzero Document identity')
    return raw


def _u32(value: object, minimum: int = 1) -> int:
    return integer(value, 'Document partition value', minimum=minimum, maximum=0xffffffff)


@dataclass(frozen=True, slots=True)
class Budget:
    max_steps: int
    max_bytes: int
    page_heads: int
    page_bytes: int

    def __post_init__(self) -> None:
        _u32(self.max_steps)
        _u32(self.max_bytes)
        integer(self.page_heads, 'heads per page', maximum=16)
        integer(self.page_bytes, 'bytes per page', maximum=self.max_bytes)


def _partition(raw: object) -> tuple[v.Interpretation, int]:
    item = v._object(raw, 'definition interpretation partition')
    v._definition(item['definition'])
    basis = v._interpretation(item['interpretation'])
    if basis.object.branch != 1: raise ValueError('Unsupported Document branch')
    return basis, _u32(item['partition'], 0)


def _owner(raw: object, conn: v.Connection, principal: int) -> int:
    item = v._object(raw, 'scope principal operation')
    if v._scope(item['scope']) != conn.scope or integer(item['principal'], 'principal', minimum=0) != principal:
        raise ValueError('Foreign Document operation')
    return v._decimal(item['operation'])


def _request(raw: object, conn: v.Connection, principal: int) -> Budget:
    item = v._object(raw, 'target operation max_steps max_bytes page_heads page_bytes')
    basis, _ = _partition(item['target'])
    if basis.object.scope != conn.scope or basis.object.branch != conn.branch: raise ValueError('Foreign Document partition')
    _owner(item['operation'], conn, principal)
    return Budget(item['max_steps'], item['max_bytes'], item['page_heads'], item['page_bytes'])


class _Owned(v._Saved):
    @classmethod
    def restore(cls, data: str) -> Self: return cls(data)

    def _checked(self, connection: v.Connection, principal: int) -> dict[str, Any]:
        raw: dict[str, Any] = self._wire()
        if raw['connection'] != connection._wire(principal): raise ValueError('Foreign Document connection')
        return raw


class Acquisition(_Owned):
    def _validate(self, value: Any) -> None:
        obj = v._object(value, 'connection request')
        _request(obj['request'], *v._connection(obj['connection']))


def prepare(connection: v.Connection, principal: int, declaration: d.Declaration, partition: int,
            operation: int, budget: Budget) -> Acquisition:
    if declaration.retired: raise ValueError('Retired Document collection')
    ordinal = integer(partition, 'Document partition', minimum=0, maximum=declaration.policy.partitions-1)
    target = dict(definition=v.DEFINITION, partition=ordinal, interpretation=d._basis(declaration.interpretation))
    identity = dict(scope=connection.scope._wire(), principal=principal, operation=str(v._wide(operation)))
    request = dict(target=target, operation=identity, max_steps=budget.max_steps, max_bytes=budget.max_bytes,
                   page_heads=budget.page_heads, page_bytes=budget.page_bytes)
    return Acquisition(encode(dict(connection=connection._wire(principal), request=request)).decode())


class Receipt(_Owned):
    def _validate(self, value: Any) -> None:
        obj = v._object(value, 'connection receipt')
        receipt = v._object(obj['receipt'], 'request cut source accepted')
        _request(receipt['request'], *v._connection(obj['connection']))
        cut = v._object(receipt['cut'], 'target observed changed_next_lsn heads_digest')
        if cut['target'] != receipt['request']['target']: raise ValueError('Changed Document collection cut')
        observed, accepted = v._position(cut['observed']), v._position(receipt['accepted'])
        changed = v._decimal(cut['changed_next_lsn'])
        if (changed > observed.next_lsn or observed.partition != accepted.partition or
            accepted.next_lsn != observed.next_lsn + 1): raise ValueError('Invalid Document acceptance position')
        if cut['heads_digest'] is not None:
            _nonzero(cut['heads_digest'], 32)
            if changed <= 1: raise ValueError('Invalid Document collection genesis')
        v._content(receipt['source'])

    @property
    def position(self) -> v.Position: return v._position(self._wire()['receipt']['cut']['observed'])

    @property
    def changed_next_lsn(self) -> int: return v._decimal(self._wire()['receipt']['cut']['changed_next_lsn'])


def acquired(original: Acquisition, value: object, inspect: bool) -> Receipt | None:
    receipt = result(value, 'receipt')
    if inspect and receipt is None: return None
    raw = result(receipt, 'collection_read')
    initial = original._wire()
    if raw['request'] != initial['request']: raise ValueError('Changed Document acquisition')
    return Receipt(encode(dict(connection=initial['connection'], receipt=raw)).decode())


def _handle(receipt: dict[str, Any]) -> dict[str, Any]:
    return dict(owner=receipt['request']['operation'], source=receipt['source'])


@dataclass(frozen=True, slots=True)
class Coverage:
    after: bytes | None
    heads: int
    steps: int
    bytes: int
    complete: bool

    @classmethod
    def _decode(cls, value: object) -> Coverage:
        obj = v._object(value, 'after heads steps bytes complete')
        out = cls(None if obj['after'] is None else _nonzero(obj['after'], 16), v._decimal(obj['heads'], 0),
                  _u32(obj['steps'], 0), _u32(obj['bytes'], 0), v._boolean(obj['complete']))
        if ((out.heads == 0) != (out.after is None) or (out.heads == 0) != (out.bytes == 0) or
            (out.steps == 0 and (out.heads or out.complete))): raise ValueError('Invalid Document coverage')
        return out


class Cursor(v._Saved):
    @classmethod
    def restore(cls, data: str) -> Cursor: return cls(data)

    def _validate(self, value: Any) -> None:
        obj = v._object(value, 'read coverage authentication')
        handle = v._object(obj['read'], 'owner source')
        owner = v._object(handle['owner'], 'scope principal operation')
        v._scope(owner['scope'])
        integer(owner['principal'], 'principal', minimum=0)
        v._decimal(owner['operation'])
        v._content(handle['source'])
        Coverage._decode(obj['coverage'])
        _nonzero(obj['authentication'], 32)

    def _for(self, receipt: dict[str, Any]) -> dict[str, Any]:
        raw: dict[str, Any] = self._wire()
        if raw['read'] != _handle(receipt): raise ValueError('Foreign Document cursor')
        coverage = self.coverage
        if coverage.steps > receipt['request']['max_steps'] or coverage.bytes > receipt['request']['max_bytes']:
            raise ValueError('Document cursor exceeds its original budget')
        return raw

    @property
    def coverage(self) -> Coverage: return Coverage._decode(self._wire()['coverage'])


def initial_cursor(receipt: dict[str, Any], value: object) -> Cursor:
    cursor = Cursor(encode(result(value, 'collection_cursor')).decode())
    cursor._for(receipt)
    if cursor.coverage != Coverage(None, 0, 0, 0, False): raise ValueError('Expected initial Document cursor')
    return cursor


@dataclass(frozen=True, slots=True)
class Cut:
    partition: int
    document: bytes
    interpretation: v.Interpretation
    merge_epoch: int
    retained_from: int
    revision: int
    state: v.Content
    accepted: v.Position

    @classmethod
    def _cut(cls, cut: object, selected_partition: object) -> Cut:
        cut = v._object(cut, 'target merge_epoch retained_from accepted_revision state accepted')
        target = v._object(cut['target'], 'partition document')
        basis, partition = _partition(target['partition'])
        selected, ordinal = _partition(selected_partition)
        pos = v._position(cut['accepted'])
        revision, retained = v._decimal(cut['accepted_revision']), v._decimal(cut['retained_from'])
        if (partition != ordinal or basis.object != selected.object or basis.revision > selected.revision or
            (basis.revision == selected.revision and basis != selected) or
            not pos.next_lsn or retained > revision):
            raise ValueError('Document head outside the retained cut')
        return cls(partition, _nonzero(target['document'], 16), basis, v._decimal(cut['merge_epoch']),
                   retained, revision, v._content(cut['state']), pos)

    def _wire(self) -> dict[str, object]:
        partition = dict(definition=v.DEFINITION, interpretation=d._basis(self.interpretation), partition=_u32(self.partition, 0))
        return dict(target=dict(partition=partition, document=_nonzero(self.document.hex(), 16).hex()),
                    merge_epoch=str(v._wide(self.merge_epoch)), retained_from=str(v._wide(self.retained_from)),
                    accepted_revision=str(v._wide(self.revision)), state=dict(bytes=str(v._wide(self.state.bytes)), sha256=v._digest(self.state.sha256)),
                    accepted=self.accepted._wire())

@dataclass(frozen=True, slots=True)
class Head(Cut):
    unresolved_conflicts: int | None
    deleted_revision: int | None
    deletion: v.Position | None

    @classmethod
    def _decode(cls, raw: object, receipt: dict[str, Any]) -> Head:
        head = cls._for_partition(raw, receipt['cut']['target'])
        observed = v._position(receipt['cut']['observed'])
        if head.accepted.partition != observed.partition or (head.deletion or head.accepted).next_lsn > v._decimal(receipt['cut']['changed_next_lsn']):
            raise ValueError('Document head outside the retained cut')
        return head

    @classmethod
    def _for_partition(cls, raw: object, selected_partition: object) -> Head:
        kind, item = v._variant(raw)
        if kind == 'live':
            obj = v._object(item, 'cut unresolved_conflicts')
            cut = obj['cut']
            conflicts = integer(obj['unresolved_conflicts'], 'conflicts', minimum=0, maximum=65535)
            deleted = deletion = None
        elif kind == 'deleted':
            obj = v._object(item, 'previous deleted_revision accepted')
            cut, conflicts = obj['previous'], None
            deleted, deletion = v._decimal(obj['deleted_revision']), v._position(obj['accepted'])
        else: raise ValueError('Unknown Document head')
        basis = Cut._cut(cut, selected_partition)
        if deletion and (deletion.partition != basis.accepted.partition or deletion.next_lsn <= basis.accepted.next_lsn or deleted != basis.revision + 1):
            raise ValueError('Invalid Document tombstone')
        return cls(basis.partition, basis.document, basis.interpretation, basis.merge_epoch, basis.retained_from,
                   basis.revision, basis.state, basis.accepted, conflicts, deleted, deletion)

    def _live_cut(self) -> dict[str, object]:
        if self.deleted_revision is not None: raise ValueError('Expected a live Document head')
        return self._wire()



@dataclass(frozen=True, slots=True)
class Page:
    heads: tuple[Head, ...]
    cursor: Cursor


def page(receipt: dict[str, Any], previous: Cursor, value: object) -> Page:
    obj = v._object(result(value, 'collection_page'), 'heads count cursor')
    count = integer(obj['count'], 'heads', minimum=0, maximum=receipt['request']['page_heads'])
    slots = obj['heads']
    if not isinstance(slots, list) or len(slots) != 16 or any(s is not None for s in slots[count:]):
        raise ValueError('Invalid Document head slots')
    heads = tuple(Head._decode(s, receipt) for s in slots[:count])
    cursor = Cursor(encode(obj['cursor']).decode())
    cursor._for(receipt)
    before, after = previous.coverage, cursor.coverage
    ids = ([before.after] if before.after is not None else []) + [head.document for head in heads]
    if (any(a >= b for a, b in zip(ids, ids[1:])) or after.after != (ids[-1] if ids else None) or
        after.heads != before.heads + count or after.steps < before.steps or
        (not before.complete and after.steps == before.steps) or after.bytes < before.bytes or
        (after.bytes == before.bytes) != (count == 0) or after.bytes - before.bytes > receipt['request']['page_bytes'] or
        (not heads and not after.complete) or (before.complete and previous != cursor)):
        raise ValueError('Invalid Document page progression')
    return Page(heads, cursor)


class Release(_Owned):
    def _validate(self, value: Any) -> None:
        obj = v._object(value, 'connection release')
        connection, principal = v._connection(obj['connection'])
        raw = v._object(obj['release'], 'target operation read')
        handle = v._object(raw['read'], 'owner source')
        basis, _ = _partition(raw['target'])
        v._content(handle['source'])
        original = _owner(handle['owner'], connection, principal)
        operation = _owner(raw['operation'], connection, principal)
        if connection.scope != basis.object.scope or connection.branch != basis.object.branch or original == operation:
            raise ValueError('Invalid Document release identity')


def prepare_release(receipt: Receipt, operation: int) -> Release:
    obj = receipt._wire()
    held = obj['receipt']
    release = dict(target=held['request']['target'], operation={**held['request']['operation'], 'operation': str(v._wide(operation))},
                   read=_handle(held))
    return Release(encode(dict(connection=obj['connection'], release=release)).decode())


def released(original: Release, value: object, inspect: bool) -> v.Position | None:
    receipt = result(value, 'receipt')
    if inspect and receipt is None: return None
    obj = v._object(result(receipt, 'collection_release'), 'release accepted')
    if obj['release'] != original._wire()['release']: raise ValueError('Changed Document release identity')
    position = v._position(obj['accepted'])
    if not position.next_lsn: raise ValueError('Invalid Document release position')
    return position
