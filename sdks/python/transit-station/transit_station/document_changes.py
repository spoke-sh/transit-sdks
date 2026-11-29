"""Typed inputs and owned results for direct Document partition changes."""
from __future__ import annotations

import base64
import builtins
import hashlib
from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any, Literal, TYPE_CHECKING

from transit_client._native import Library, encode
from transit_client._worker import Worker
from transit_client.types import integer, owned_bytes
from . import catalog_values as v, document_collection as documents, document_catalog as catalog

if TYPE_CHECKING:
    from . import document_revision


def _binary(data: bytes, limit: int = 65536) -> dict[str, str]:
    return dict(base64=base64.b64encode(owned_bytes(data, limit)).decode('ascii'))


def _bytes(raw: object) -> bytes:
    encoded = v._object(raw, 'base64')['base64']
    if not isinstance(encoded, str) or len(encoded) > 87384:
        raise ValueError('Invalid encoded binary')
    value = base64.b64decode(encoded, validate=True)
    if _binary(value)['base64'] != encoded:
        raise ValueError('Noncanonical encoded binary')
    return value


def _wide(value: int, minimum: int = 1) -> str:
    return str(v._wide(value, minimum=minimum))


@dataclass(frozen=True, slots=True)
class DocumentDot:
    replica: bytes = bytes(16)
    sequence: int = 0
    ordinal: int = 0

    def _wire(self) -> dict[str, object]:
        return dict(replica=v._hex(owned_bytes(self.replica, 16).hex(), 16, True).hex(),
                    sequence=_wide(self.sequence, 0), ordinal=integer(self.ordinal, 'operation ordinal', minimum=0, maximum=65535))


@dataclass(frozen=True, slots=True)
class DocumentScalar:
    kind: Literal['null_value', 'map', 'list', 'text', 'boolean', 'signed', 'unsigned', 'float', 'string', 'binary']
    value: None | int | bool | float | str | bytes = None

    def _wire(self) -> dict[str, object]:
        value = self.value
        encoded: object
        if self.kind in ('null_value', 'map', 'list', 'text') and value is None: encoded = {}
        elif self.kind == 'boolean' and type(value) is bool: encoded = value
        elif self.kind == 'unsigned': encoded = str(v._wide(value, minimum=0))
        elif self.kind == 'signed': encoded = str(integer(value, 'signed scalar', minimum=-(1 << 63), maximum=(1 << 63)-1))
        elif self.kind == 'float' and type(value) is float and math.isfinite(value): encoded = value
        elif self.kind == 'string' and isinstance(value, str): encoded = value
        elif self.kind == 'binary' and isinstance(value, bytes): encoded = _binary(value)
        else: raise ValueError('Invalid causal Document scalar')
        return {self.kind: encoded}


@dataclass(frozen=True, slots=True)
class MapEdit:
    field: str
    value: DocumentScalar | None
    object: DocumentDot = DocumentDot()
    observed: tuple[DocumentDot, ...] = ()

    def _wire(self) -> dict[str, builtins.object]:
        return dict(field=self.field, object=self.object._wire(), observed=[dot._wire() for dot in self.observed],
                    value=None if self.value is None else self.value._wire())


@dataclass(frozen=True, slots=True)
class SequenceInsert:
    object: DocumentDot
    value: DocumentScalar
    anchor: DocumentDot = DocumentDot()
    offset: int = 0

    def _wire(self) -> dict[str, builtins.object]:
        anchor = dict(span=self.anchor._wire(), offset=integer(self.offset, 'anchor offset', minimum=0, maximum=2**32-1))
        return dict(object=self.object._wire(), field='', sequence=dict(insert=anchor), observed=[], value=self.value._wire())


@dataclass(frozen=True, slots=True)
class ElementSet:
    object: DocumentDot
    element: DocumentDot
    value: DocumentScalar
    observed: tuple[DocumentDot, ...] = ()

    def _wire(self) -> dict[str, builtins.object]:
        return dict(object=self.object._wire(), field='', sequence=dict(set=self.element._wire()),
                    observed=[dot._wire() for dot in self.observed], value=self.value._wire())


@dataclass(frozen=True, slots=True)
class SpanErase:
    object: DocumentDot
    span: DocumentDot
    start: int
    end: int

    def _wire(self) -> dict[str, builtins.object]:
        start = integer(self.start, 'range start', minimum=0, maximum=2**32-1)
        end = integer(self.end, 'range end', minimum=start + 1, maximum=2**32-1)
        return dict(object=self.object._wire(), field='', sequence=dict(erase=dict(span=self.span._wire(), start=start, end=end)),
                    observed=[], value=None)


@dataclass(frozen=True, slots=True)
class CausalChange:
    replica: bytes
    sequence: int
    edits: tuple[MapEdit | SequenceInsert | ElementSet | SpanErase, ...]

    def _wire(self) -> dict[str, object]:
        return dict(causal=dict(replica=documents._nonzero(owned_bytes(self.replica, 16).hex(), 16).hex(),
                                sequence=_wide(self.sequence), edits=[edit._wire() for edit in self.edits]))


@dataclass(frozen=True, slots=True)
class OrderedNode:
    depth: int
    kind: Literal['map', 'list', 'element', 'attribute', 'string', 'binary', 'number', 'boolean',
                  'signed', 'unsigned', 'float', 'null_value', 'missing', 'type_error', 'conflict',
                  'text', 'comment', 'processing_instruction']
    name: str = ''
    value: bytes = b''
    span: tuple[int, int, int] | None = None

    def _wire(self) -> dict[str, object]:
        span = self.span
        return dict(depth=documents._u32(self.depth, 0), kind=self.kind, name=self.name, value=_binary(self.value),
                    span=None if span is None else dict(part=_wide(span[0]), start=_wide(span[1], 0), end=_wide(span[2], 0)))


@dataclass(frozen=True, slots=True)
class OrderedChange:
    nodes: tuple[OrderedNode, ...]
    path: tuple[int, ...] = ()
    parts: tuple[tuple[int, bytes], ...] = ()

    def _wire(self) -> dict[str, object]:
        return dict(ordered=dict(path=[documents._u32(child, 0) for child in self.path],
                                 parts=[dict(id=_wide(part), content=_binary(data)) for part, data in self.parts],
                                 nodes=[node._wire() for node in self.nodes]))


@dataclass(frozen=True, slots=True)
class DocumentReplica:
    identity: bytes
    sequence: int


@dataclass(frozen=True, slots=True)
class DocumentLineage:
    profile: Literal['causal_crdt', 'versioned']
    merge_epoch: int
    base_revision: int
    replica: DocumentReplica | None = None
    parent_revision: int | None = None
    raw_span: tuple[int, int, int] | None = None

    def _wire(self) -> dict[str, object]:
        profile = v._one_of(self.profile, ('causal_crdt', 'versioned'))
        epoch, base = _wide(self.merge_epoch), _wide(self.base_revision, 0)
        parent = None if self.parent_revision is None else _wide(self.parent_revision)
        if profile == 'causal_crdt' and (parent is not None or self.replica is None):
            raise ValueError('A causal change requires a replica and sequence')
        if parent is not None and (self.base_revision == 0 or parent == base): raise ValueError('Invalid Document parent')
        replica = None
        if self.replica is not None:
            sequence = v._wide(self.replica.sequence)
            replica = dict(id=documents._nonzero(self.replica.identity.hex(), 16).hex(), epoch=epoch,
                           sequence=str(sequence), preceding_sequence=str(sequence - 1))
        span = None
        if self.raw_span is not None:
            part, start, end = self.raw_span
            if end < start: raise ValueError('Invalid Document byte span')
            span = dict(part_id=documents._u32(part), byte_start=documents._u32(start, 0), byte_end=documents._u32(end, 0))
        return dict(profile=profile, merge_epoch=epoch, base_revision=base, parent_revision=parent, replica=replica, raw_span=span)


@dataclass(frozen=True, slots=True)
class VersionedMerge:
    expected: documents.Cut
    base: document_revision.Receipt
    left: document_revision.Receipt
    right: document_revision.Receipt

    def _wire(self) -> dict[str, object]:
        pins = [pin._wire() for pin in (self.base, self.left, self.right)]
        if any(pin['connection'] != pins[0]['connection'] for pin in pins[1:]):
            raise ValueError('Merge inputs must belong to one Document connection')
        return dict(merge=dict(expected=self.expected._wire(), base=pins[0]['receipt'],
                               left=pins[1]['receipt'], right=pins[2]['receipt']))


Change = CausalChange | OrderedChange | VersionedMerge


@dataclass(frozen=True, slots=True)
class Prepared:
    document: bytes
    lineage: DocumentLineage
    operations: int
    payload: bytes


def request(document: bytes, merge_epoch: int, base_revision: int, change: Change, byte_limit: int) -> dict[str, Any]:
    return dict(definition=v.DEFINITION, document=documents._nonzero(owned_bytes(document, 16).hex(), 16).hex(),
                merge_epoch=_wide(merge_epoch), base_revision=_wide(base_revision, 0), change=change._wire(),
                byte_limit=integer(byte_limit, 'encoded change bytes', maximum=65536))


def prepare(document: bytes, merge_epoch: int, base_revision: int, change: Change, *,
            byte_limit: int = 65536, native_directory: Path | None = None) -> Prepared:
    """Prepare a catalog Document proposal before connecting to its partition."""
    original = request(document, merge_epoch, base_revision, change, byte_limit)
    data = encode({'prepare': original})
    api = Library('station', Path(__file__).with_name('station-abi.json'), native_directory)
    worker = Worker(api.contract['minimum_stack_bytes'])
    try:
        response = worker.call(lambda: api.call('station_document_codec', data, len(data)))
        return prepared(original, v._object(response, 'prepared')['prepared'])
    finally:
        worker.close(lambda: None)


def prepared(original: dict[str, Any], raw: object) -> Prepared:
    item = v._object(raw, 'definition document lineage operations payload')
    v._definition(item['definition'])
    epoch, base = int(original['merge_epoch']), int(original['base_revision'])
    causal = original['change'].get('causal')
    if causal is None:
        merge = original['change'].get('merge')
        parent = None if merge is None else min(v._decimal(merge['left']['through_revision']), v._decimal(merge['right']['through_revision']))
        lineage = DocumentLineage('versioned', epoch, base, parent_revision=parent)
        operations = 1
    else:
        lineage = DocumentLineage('causal_crdt', epoch, base,
                                  DocumentReplica(bytes.fromhex(causal['replica']), int(causal['sequence'])))
        operations = len(causal['edits'])
    payload = _bytes(item['payload'])
    if (item['document'] != original['document'] or item['lineage'] != lineage._wire() or
        integer(item['operations'], 'operations', maximum=65535) != operations or not 0 < len(payload) <= original['byte_limit']):
        raise ValueError('Changed prepared Document input')
    return Prepared(bytes.fromhex(original['document']), lineage, operations, payload)

def _lineage(raw: object) -> DocumentLineage:
    item = v._object(raw, 'profile merge_epoch base_revision parent_revision replica raw_span')
    replica = None
    if item['replica'] is not None:
        value = v._object(item['replica'], 'id epoch sequence preceding_sequence')
        replica = DocumentReplica(documents._nonzero(value['id'], 16), v._decimal(value['sequence']))
    span = None
    if item['raw_span'] is not None:
        value = v._object(item['raw_span'], 'part_id byte_start byte_end')
        span = (documents._u32(value['part_id']), documents._u32(value['byte_start'], 0), documents._u32(value['byte_end'], 0))
    parent = item['parent_revision']
    result = DocumentLineage(item['profile'], v._decimal(item['merge_epoch']), v._decimal(item['base_revision'], 0),
                             replica, None if parent is None else v._decimal(parent), span)
    if result._wire() != item: raise ValueError('Invalid saved Document lineage')
    return result


class Mutation(documents._Owned):
    """Exact target, operation and payload for submission or original-outcome recovery."""

    def _validate(self, raw: Any) -> None:
        item = v._object(raw, 'connection work payload')
        connection, principal = v._connection(item['connection'])
        mutation = v._object(item['work'], 'target operation lineage operations payload')
        target = v._object(mutation['target'], 'partition document')
        basis, _ = documents._partition(target['partition'])
        if basis.object.scope != connection.scope or basis.object.branch != connection.branch:
            raise ValueError('Foreign Document partition')
        documents._nonzero(target['document'], 16)
        documents._owner(mutation['operation'], connection, principal)
        _lineage(mutation['lineage'])
        integer(mutation['operations'], 'operations', maximum=65535)
        payload = _bytes(item['payload'])
        content = v._content(mutation['payload'])
        if not payload or len(payload) != content.bytes or hashlib.sha256(payload).hexdigest() != content.sha256:
            raise ValueError('Changed saved Document payload')


def bind(connection: v.Connection, principal: int, declaration: catalog.Declaration, partition: int,
         operation: int, change: Prepared) -> Mutation:
    if (declaration.retired or declaration.policy.profile != change.lineage.profile or
        change.operations > declaration.limits.operations_per_change or len(change.payload) > declaration.limits.change_bytes):
        raise ValueError('Change outside the declared Document policy')
    target = dict(partition=dict(definition=v.DEFINITION, interpretation=catalog._basis(declaration.interpretation),
                                 partition=integer(partition, 'partition', minimum=0, maximum=declaration.policy.partitions-1)),
                  document=change.document.hex())
    identity = dict(scope=connection.scope._wire(), principal=principal, operation=_wide(operation))
    work = dict(target=target, operation=identity, lineage=change.lineage._wire(), operations=change.operations,
                payload=dict(bytes=str(len(change.payload)), sha256=hashlib.sha256(change.payload).hexdigest()))
    return Mutation(encode(dict(connection=connection._wire(principal), work=work, payload=_binary(change.payload))).decode())


@dataclass(frozen=True, slots=True)
class MutationReceipt:
    original: Mutation
    accepted_revision: int
    state: v.Content
    unresolved_conflicts: int
    accepted: v.Position


def receipt(original: Mutation, raw: object, inspect: bool) -> MutationReceipt | None:
    item = documents.result(raw, 'receipt')
    if item is None and inspect: return None
    mutation = v._object(documents.result(item, 'mutation'), 'mutation accepted_revision state unresolved_conflicts accepted')
    work = original._wire()['work']
    revision, accepted = v._decimal(mutation['accepted_revision']), v._position(mutation['accepted'])
    basis = _lineage(work['lineage'])
    if mutation['mutation'] != work or revision <= max(basis.base_revision, basis.parent_revision or 0) or not accepted.next_lsn:
        raise ValueError('Changed Document mutation receipt')
    return MutationReceipt(original, revision, v._content(mutation['state']),
                           integer(mutation['unresolved_conflicts'], 'conflicts', minimum=0, maximum=65535), accepted)
