"""Queue-backed Station callbacks. Only the signed database owner settles a turn."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from enum import Enum
import inspect
import math
from typing import Any, Callable, Literal

from transit_client._native import encode
from transit_client.errors import HandlerError, IncompatibleNative, TurnExpired, UncertainOperation
from transit_client.types import integer, owned_bytes

from . import catalog_values as v, logical_values as logical, document_collection as documents
from .document_catalog import _basis


def _binary(data: bytes, limit: int = 65536) -> dict[str, str]:
    return dict(base64=base64.b64encode(owned_bytes(data, limit)).decode('ascii'))


def _bytes(raw: object) -> bytes:
    encoded = v._object(raw, 'base64')['base64']
    if not isinstance(encoded, str) or len(encoded) > 87384:
        raise ValueError('Invalid Station binary')
    value = base64.b64decode(encoded, validate=True)
    if _binary(value)['base64'] != encoded:
        raise ValueError('Noncanonical Station binary')
    return value


def _wide(value: int, minimum: int = 1) -> str:
    return str(v._wide(value, minimum=minimum))


@dataclass(frozen=True, slots=True)
class Partition:
    interpretation: v.Interpretation
    index: int

    def _wire(self) -> dict[str, object]:
        return dict(definition=v.DEFINITION, interpretation=_basis(self.interpretation),
                    partition=integer(self.index, 'partition', minimum=0, maximum=0xffffffff))

    @classmethod
    def _decode(cls, raw: object) -> Partition:
        item = v._object(raw, 'definition interpretation partition')
        v._definition(item['definition'])
        result = cls(v._interpretation(item['interpretation']), item['partition'])
        if result._wire() != raw: raise ValueError('Invalid Station partition')
        return result


@dataclass(frozen=True, slots=True)
class TurnLimits:
    bytes: int = 65536
    reads: int = 16
    writes: int = 16
    outputs: int = 4

    def _wire(self) -> dict[str, object]:
        return dict(bytes=str(integer(self.bytes, 'turn bytes', maximum=65536)),
                    reads=integer(self.reads, 'reads', maximum=16),
                    writes=integer(self.writes, 'writes', maximum=16),
                    outputs=integer(self.outputs, 'outputs', minimum=0, maximum=4))


@dataclass(frozen=True, slots=True)
class TransactionLimits:
    resident_bytes: int
    workspace_bytes: int
    participants: int
    statements: int
    savepoints: int

    def _wire(self) -> dict[str, object]:
        return dict(resident_bytes=_wide(self.resident_bytes), workspace_bytes=_wide(self.workspace_bytes),
                    participants=_wide(self.participants), statements=_wide(self.statements),
                    savepoints=integer(self.savepoints, 'savepoints', minimum=0, maximum=0xffffffff))


@dataclass(frozen=True, slots=True)
class Declaration:
    connection: v.Connection
    principal: int
    namespace: int
    pid: int
    code: int
    behavior: str
    control: v.Interpretation
    state: v.Interpretation
    table: v.Interpretation
    table_name: str
    inbox: Partition
    journal: Partition
    outbox: Partition
    lease_ms: int
    limits: TurnLimits
    transaction: TransactionLimits
    protocol: Literal['raw_cast', 'envelope']
    workload: str | None = None
    mailboxes: tuple[Partition, ...] = ()
    timers: Partition | None = None
    max_conflict_retries: int = 8
    document: Partition | None = None

    def _wire(self) -> dict[str, object]:
        if len(self.mailboxes) > 4: raise ValueError('Too many declared mailboxes')
        return dict(definition=v.DEFINITION, connection=self.connection._wire(self.principal),
                    namespace=_wide(self.namespace), pid=_wide(self.pid), code=integer(self.code, 'code', maximum=0xffffffff),
                    workload=None if self.workload is None else v._digest(self.workload), behavior=v._digest(self.behavior),
                    document=None if self.document is None else self.document._wire(),
                    control=_basis(self.control), state=_basis(self.state), table=_basis(self.table),
                    table_name=v._name(self.table_name), inbox=self.inbox._wire(), journal=self.journal._wire(),
                    outbox=self.outbox._wire(), lease_ms=_wide(self.lease_ms), limits=self.limits._wire(),
                    transaction=self.transaction._wire(), protocol=v._one_of(self.protocol, ('raw_cast', 'envelope')),
                    mailboxes=[m._wire() for m in self.mailboxes], timers=None if self.timers is None else self.timers._wire(),
                    max_conflict_retries=integer(self.max_conflict_retries, 'retries', minimum=0, maximum=255))


@dataclass(frozen=True, slots=True)
class Binding:
    actor: Declaration
    principal: int
    generation: int

    def _wire(self) -> dict[str, object]:
        actor = self.actor._wire()
        activation = dict(realm=_wide(self.actor.connection.scope.resource.realm), pid=actor['pid'],
                          principal=_wide(self.principal, 0), generation=_wide(self.generation), code=actor['code'],
                          workload=actor['workload'], input=None)
        return dict(actor=actor, activation=activation)

    def save(self) -> str:
        return encode(self._wire()).decode()

    @classmethod
    def restore(cls, saved: str) -> Binding:
        raw = v._object(v._saved(v._text(saved, 65536)), 'actor activation')
        a = v._object(raw['actor'], 'definition connection namespace pid code workload behavior control state table document table_name inbox journal outbox lease_ms limits transaction protocol mailboxes timers max_conflict_retries')
        conn, principal = v._connection(a['connection'])
        t = v._object(a['limits'], 'bytes reads writes outputs')
        tx = v._object(a['transaction'], 'resident_bytes workspace_bytes participants statements savepoints')
        activation = v._object(raw['activation'], 'realm pid principal generation code workload input')
        if not isinstance(a['mailboxes'], list) or len(a['mailboxes']) > 4: raise ValueError('Invalid Station mailboxes')
        actor = Declaration(conn, principal, v._decimal(a['namespace']), v._decimal(a['pid']), a['code'], a['behavior'],
                            v._interpretation(a['control']), v._interpretation(a['state']), v._interpretation(a['table']),
                            a['table_name'], Partition._decode(a['inbox']), Partition._decode(a['journal']), Partition._decode(a['outbox']),
                            v._decimal(a['lease_ms']), TurnLimits(v._decimal(t['bytes']), t['reads'], t['writes'], t['outputs']),
                            TransactionLimits(v._decimal(tx['resident_bytes']), v._decimal(tx['workspace_bytes']),
                                              v._decimal(tx['participants']), v._decimal(tx['statements']), tx['savepoints']),
                            a['protocol'], a['workload'], tuple(Partition._decode(m) for m in a['mailboxes']),
                            None if a['timers'] is None else Partition._decode(a['timers']), a['max_conflict_retries'],
                            None if a['document'] is None else Partition._decode(a['document']))
        result = cls(actor, v._decimal(activation['principal'], 0), v._decimal(activation['generation']))
        if result._wire() != raw: raise ValueError('Invalid or foreign Station binding')
        return result


class Result(str, Enum):
    IDLE = 'idle'
    COMMITTED = 'committed'
    RECOVERING = 'recovering'
    BLOCKED = 'blocked'


@dataclass(frozen=True, slots=True)
class Operation:
    scope: v.Scope
    principal: int
    operation: int

    @classmethod
    def _decode(cls, raw: object) -> Operation:
        obj = v._object(raw, 'scope principal operation')
        return cls(v._scope(obj['scope']), integer(obj['principal'], 'principal', minimum=0), v._decimal(obj['operation']))


@dataclass(frozen=True, slots=True)
class Input:
    queue: Partition
    claim_turn: int
    operation: Operation
    ordinal: int
    kind: str
    correlation: int
    body: bytes
    origin: Origin | None


@dataclass(frozen=True, slots=True)
class Origin:
    kind: str
    principal: int
    realm: int | None = None
    pid: int | None = None
    generation: int | None = None
    code: int | None = None
    workload: str | None = None
    transaction: Operation | None = None

    @classmethod
    def _decode(cls, raw: object) -> Origin:
        kind, data = v._variant(raw)
        if kind in ('external', 'observer'): return cls(kind, v._decimal(data, 0))
        if kind != 'actor': raise ValueError('Invalid Station origin')
        obj = v._object(data, 'realm pid principal generation code workload transaction')
        return cls(kind, v._decimal(obj['principal'], 0), v._decimal(obj['realm']), v._decimal(obj['pid']),
                   v._decimal(obj['generation']), integer(obj['code'], 'code', maximum=0xffffffff),
                   None if obj['workload'] is None else v._digest(obj['workload']), Operation._decode(obj['transaction']))


@dataclass(frozen=True, slots=True)
class State:
    declaration: str
    initialized: bool
    next_turn: int
    completed: int
    blocked: bool
    retired: bool
    pending: Operation | None


@dataclass(frozen=True, slots=True)
class Wait:
    phase: str
    target_pid: int
    target_inbox: Partition
    deadline_ms: int | None
    observer: int | None
    created_turn: int
    resolution_turn: int


Call = Callable[[dict[str, object]], Any]


def _done(raw: object) -> None:
    if raw != {'done': {}}: raise IncompatibleNative('Invalid Station completion')


class Session:
    """Bound to one catalog handle. A replacement reopens the durable actor head."""
    def __init__(self, call: Call, binding: Binding):
        self._call, self.binding = call, binding
        _done(call({'bind': binding._wire()}))

    def bootstrap(self) -> None: _done(self._call({'bootstrap': {}}))

    def inspect(self) -> State:
        raw = v._object(self._call({'inspect': {}}), 'state')['state']
        item = v._object(raw, 'declaration initialized next_turn completed blocked retired pending')
        return State(v._digest(item['declaration']), v._boolean(item['initialized']), v._decimal(item['next_turn']),
                     v._decimal(item['completed'], 0), v._boolean(item['blocked']), v._boolean(item['retired']),
                     None if item['pending'] is None else Operation._decode(item['pending']))

    def retry_blocked(self) -> None: _done(self._call({'retry_blocked': {}}))

    def release_input(self, claim_turn: int) -> v.Position:
        """Close the settled claim's payload read. Retrying its original ordinal is safe."""
        ordinal = _wide(claim_turn)
        result = self._call({'release_input': ordinal})
        try:
            receipt = v._object(v._object(result, 'released')['released'], 'release accepted')
            release = v._object(receipt['release'], 'operation claim')
            claim = v._object(release['claim'], 'claim accepted observed_ms expires_ms rows leases')
            request = v._object(claim['claim'], 'target operation maximum lease_ms predicate')
            if Partition._decode(request['target']) != self.binding.actor.inbox:
                raise ValueError('Foreign Station claim')
            owner = Operation._decode(release['operation'])
            if owner.scope != self.binding.actor.connection.scope or owner.principal != self.binding.principal:
                raise ValueError('Foreign Station release')
            saved, accepted = v._position(claim['accepted']), v._position(receipt['accepted'])
            if accepted.partition != saved.partition or accepted.next_lsn <= saved.next_lsn:
                raise ValueError('Invalid Station release position')
            return accepted
        except (TypeError, ValueError, KeyError) as cause:
            raise UncertainOperation(phase='behavior_release_input',
                                     recovery=encode(dict(binding=self.binding._wire(), claim_turn=ordinal))) from cause

    def open(self, failure: Literal['block_input', 'stop'] = 'block_input') -> Turn | Result:
        result = self._call({'open': v._one_of(failure, ('block_input', 'stop'))})
        try:
            tag, raw = v._variant(result)
            if tag == 'result': return Result(raw)
            if tag != 'ready': raise ValueError('Invalid Station dispatch')
            return Turn(self._call, self.binding, raw)
        except (TypeError, ValueError, KeyError) as cause:
            raise UncertainOperation(phase='behavior_open', recovery=self.binding.save().encode()) from cause

    def step(self, handler: Callable[[Turn], None], failure: Literal['block_input', 'stop'] = 'block_input') -> Result:
        turn = self.open(failure)
        if isinstance(turn, Result): return turn
        try:
            callback: Callable[[Turn], object] = handler
            returned = callback(turn)
            if inspect.iscoroutine(returned):
                returned.close()
            if returned is not None:
                raise HandlerError('A synchronous Station callback must return None')
        except BaseException:
            turn.fail()
            raise
        return turn.finish()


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
    kind: Literal['null_value', 'map', 'boolean', 'signed', 'unsigned', 'float', 'string', 'binary']
    value: None | int | bool | float | str | bytes = None

    def _wire(self) -> dict[str, object]:
        value = self.value
        if self.kind in ('null_value', 'map') and value is None: encoded = {}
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

    def _wire(self) -> dict[str, object]:
        return dict(field=self.field, object=self.object._wire(), observed=[dot._wire() for dot in self.observed],
                    value=None if self.value is None else self.value._wire())


@dataclass(frozen=True, slots=True)
class CausalChange:
    replica: bytes
    sequence: int
    edits: tuple[MapEdit, ...]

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


class Turn:
    """Borrowed callback scope. Its input and returned values are owned Python data."""
    def __init__(self, call: Call, binding: Binding, raw: object):
        event = v._object(raw, 'scope claim_turn source kind correlation origin input')
        scope = v._object(event['scope'], 'handle declaration principal generation turn')
        v._hex(scope['handle'], 16, True)
        v._digest(scope['declaration'])
        if v._decimal(scope['principal'], 0) != binding.principal or v._decimal(scope['generation']) != binding.generation:
            raise ValueError('Station activation changed')
        self.turn = v._decimal(scope['turn'])
        source = v._object(event['source'], 'target operation ordinal')
        queue = Partition._decode(source['target'])
        operation = Operation._decode(source['operation'])
        if queue != binding.actor.inbox or operation.scope != queue.interpretation.object.scope: raise ValueError('Foreign Station input')
        claim_turn = v._decimal(event['claim_turn'])
        if claim_turn > self.turn: raise ValueError('Invalid input claim turn')
        self.input = Input(queue, claim_turn, operation, integer(source['ordinal'], 'ordinal', minimum=0, maximum=0xffffffff),
                           v._one_of(event['kind'], ('cast', 'call', 'reply', 'cancel', 'timeout')),
                           v._decimal(event['correlation'], 0), _bytes(event['input']),
                           None if event['origin'] is None else Origin._decode(event['origin']))
        self._scope, self._call, self._binding, self._closed = scope, call, binding, False

    def _work(self, name: str, work: object) -> Any:
        if self._closed: raise TurnExpired('Station turn is closed')
        return self._call({'apply': dict(scope=self._scope, work={name: work})})

    def get(self, key: bytes) -> bytes | None:
        data = v._object(self._work('get', _binary(key)), 'value')['value']
        return None if data is None else _bytes(data)

    def put(self, key: bytes, value: bytes) -> None: _done(self._work('put', dict(key=_binary(key), value=_binary(value))))
    def delete(self, key: bytes) -> None: _done(self._work('delete', _binary(key)))
    def journal(self, value: bytes) -> None: _done(self._work('journal', _binary(value)))
    def emit(self, value: bytes) -> None: _done(self._work('emit', _binary(value)))

    def document_head(self, document: bytes) -> documents.Head | None:
        identity = documents._nonzero(document.hex(), 16)
        raw = v._object(self._work('document_head', identity.hex()), 'document_head')['document_head']
        partition = self._binding.actor.document
        if partition is None: raise ValueError('Undeclared Station Document')
        if raw is None: return None
        head = documents.Head._for_partition(raw, partition._wire())
        if head.document != identity: raise ValueError('Foreign Document head')
        return head

    def change_document(self, document: bytes, merge_epoch: int, base_revision: int, change: CausalChange | OrderedChange, *, byte_limit: int = 65536) -> None:
        _done(self._work('document_change', dict(definition=v.DEFINITION, document=documents._nonzero(owned_bytes(document, 16).hex(), 16).hex(),
                         merge_epoch=_wide(merge_epoch), base_revision=_wide(base_revision, 0), change=change._wire(),
                         byte_limit=integer(byte_limit, 'encoded change bytes', maximum=65536))))

    def write_document(self, document: bytes, lineage: DocumentLineage, operations: int, payload: bytes) -> None:
        _done(self._work('document_mutation', dict(definition=v.DEFINITION, document=documents._nonzero(document.hex(), 16).hex(),
                         lineage=lineage._wire(), operations=integer(operations, 'operations', maximum=65535), payload=_binary(payload))))

    def delete_document(self, expected: documents.Head) -> None:
        _done(self._work('document_delete', expected._live_cut()))

    def read_table(self, key: tuple[tuple[logical.Field, logical.Cell], ...]) -> tuple[tuple[logical.Field, logical.Cell], ...] | None:
        if len(key) > 128: raise ValueError('Too many Table key columns')
        raw = self._work('read_table', [dict(field=logical.field_wire(f), cell=logical.cell_wire(c)) for f, c in key])
        row = v._object(raw, 'row')['row']
        if row is None: return None
        if not isinstance(row, list) or len(row) > 128: raise ValueError('Invalid Station Table row')
        cells = [v._object(item, 'field cell') for item in row]
        return tuple((logical.field_from_wire(item['field']), logical.cell_from_wire(item['cell'])) for item in cells)

    def table(self, sql: str, parameters: tuple[tuple[logical.Descriptor, logical.Atom] | None, ...] = ()) -> None:
        if len(parameters) > 128: raise ValueError('Too many Table parameters')
        args = [None if p is None else dict(type=logical.type_wire(p[0]), atom=logical.atom_wire(p[1])) for p in parameters]
        _done(self._work('table', dict(sql=v._text(sql, 65536), parameters=args)))

    def cast(self, inbox: Partition, pid: int, payload: bytes) -> None:
        _done(self._work('cast', dict(inbox=inbox._wire(), pid=_wide(pid), payload=_binary(payload))))

    def call(self, inbox: Partition, pid: int, payload: bytes, *, deadline_ms: int | None = None, observer: int | None = None) -> int:
        message = dict(inbox=inbox._wire(), pid=_wide(pid), payload=_binary(payload))
        result = self._work('call', dict(message=message, deadline_ms=None if deadline_ms is None else _wide(deadline_ms),
                                         observer=None if observer is None else _wide(observer)))
        return v._decimal(v._object(result, 'correlation')['correlation'])

    def reply(self, inbox: Partition, payload: bytes) -> None:
        _done(self._work('reply', dict(inbox=inbox._wire(), payload=_binary(payload))))

    def waiting(self, correlation: int) -> Wait | None:
        value = v._object(self._work('waiting', _wide(correlation)), 'waiting')['waiting']
        if value is None: return None
        obj = v._object(value, 'version definition phase target_pid target_inbox deadline_ms observer created_turn resolution_turn')
        v._definition(obj['definition'])
        if obj['version'] != 1: raise ValueError('Invalid Station wait version')
        return Wait(v._one_of(obj['phase'], ('waiting', 'replied', 'timed_out', 'cancelled')), v._decimal(obj['target_pid']),
                    Partition._decode(obj['target_inbox']), None if obj['deadline_ms'] is None else v._decimal(obj['deadline_ms']),
                    None if obj['observer'] is None else v._decimal(obj['observer']), v._decimal(obj['created_turn']), v._decimal(obj['resolution_turn'], 0))

    def cancel_wait(self, correlation: int) -> None: _done(self._work('cancel_wait', _wide(correlation)))

    def _settle(self, name: str) -> Result:
        if self._closed: raise TurnExpired('Station turn is closed')
        self._closed = True
        result = self._call({name: self._scope})
        try: return Result(v._object(result, 'result')['result'])
        except (TypeError, ValueError) as cause:
            raise UncertainOperation(phase='behavior_' + name, recovery=self._binding.save().encode()) from cause

    def finish(self) -> Result: return self._settle('finish')
    def fail(self) -> Result: return self._settle('fail')
