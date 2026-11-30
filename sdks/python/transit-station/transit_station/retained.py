"""Signed, resumable reads and cancellation for a finite retained query."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Literal
from transit_client._native import encode
from transit_client.errors import IncompatibleNative, UncertainOperation
from transit_client.types import integer, owned_bytes
from . import catalog_values as v
from ._query_handle import QueryHandle
from .logical_values import Atom, atom_wire


@dataclass(frozen=True, slots=True)
class Reference:
    """Saved language-neutral job slot and the original source policy objects."""
    slot: str
    database: int
    schema: int
    object_id: int
    kind: Literal['table', 'kv', 'document']

    def __post_init__(self) -> None:
        slot = v._object(v._saved(self.slot), 'definition store upload job source request')
        v._definition(slot['definition'])
        store = v._interpretation(slot['store']).object
        if slot['upload'] is not None:
            upload = v._interpretation(slot['upload']).object
            if upload.scope != store.scope or upload.branch != store.branch or upload == store:
                raise ValueError('Upload and result stores must be distinct objects on the same branch')
        job = v._object(slot['job'], 'scope principal operation')
        if v._scope(job['scope']) != store.scope:
            raise ValueError('Job and result store require the same catalog')
        integer(job['principal'], 'principal', minimum=0)
        integer(slot['source'], 'source', minimum=0, maximum=0xffffffff)
        v._decimal(job['operation'])
        v._content(slot['request'])
        if self.kind not in ('table', 'kv', 'document'):
            raise ValueError('Unknown retained source kind')
        for native in (self.database, self.schema, self.object_id):
            v._wide(native)
        if len({self.database, self.schema, self.object_id}) != 3:
            raise ValueError('Expected distinct policy objects')


@dataclass(frozen=True, slots=True)
class Cursor:
    index: int = 0
    rows: int = 0
    previous: bytes = bytes(32)
    done: bool = False
    basis: bytes | None = None
    schema: bytes | None = None

    def __post_init__(self) -> None:
        v._wide(self.index, 'index', 0)
        v._wide(self.rows, 'rows', 0)
        v._boolean(self.done)
        for name in ('previous', 'basis', 'schema'):
            value = getattr(self, name)
            if value is None and name != 'previous':
                continue
            digest = owned_bytes(value, 32)
            if len(digest) != 32:
                raise ValueError('Expected a 32-byte retained query digest')
            object.__setattr__(self, name, digest)
        if self.index == 0:
            if self.rows or self.done or any(self.previous) or self.basis is not None or self.schema is not None:
                raise ValueError('Invalid start cursor')
        elif self.basis is None or self.schema is None:
            raise ValueError('Resuming requires the original basis and schema')

    def _wire(self) -> dict[str, object]:
        source = None
        if self.basis is not None and self.schema is not None:
            source = {'basis': self.basis.hex(), 'schema': self.schema.hex()}
        return dict(index=str(self.index), rows=str(self.rows), previous=self.previous.hex(), done=self.done, source=source)

    @classmethod
    def _read(cls, data: object) -> Cursor:
        fields = v._object(data, 'index rows previous done source')
        source = v._object(fields['source'], 'basis schema')
        return cls(v._decimal(fields['index']), v._decimal(fields['rows'], 0), v._hex(fields['previous'], 32, True),
                   v._boolean(fields['done']), v._hex(source['basis'], 32, True), v._hex(source['schema'], 32, True))


@dataclass(frozen=True, slots=True)
class Page:
    arrow: bytes
    rows: int
    total: int | None
    cursor: Cursor
    commitments: tuple[bytes, ...]


@dataclass(frozen=True, slots=True)
class Prepared:
    """Save the original bytes before sending a cancellation."""
    data: str

    def __post_init__(self) -> None:
        v._text(self.data, 16384)


@dataclass(frozen=True, slots=True)
class SelectOperations:
    job: int
    pin: int
    append: int
    release: int | None = None

    def _wire(self) -> dict[str, str]:
        ids = {key: str(v._wide(getattr(self, key))) for key in ('job', 'pin', 'append')}
        if self.release is not None:
            ids['release'] = str(v._wide(self.release))
        if len(set(ids.values())) != len(ids):
            raise ValueError('Expected distinct original operations')
        return ids


@dataclass(frozen=True, slots=True)
class SelectPublication:
    """Persist the exact signed publication and its result reference together."""
    saved: str
    reference: Reference

    def __post_init__(self) -> None:
        v._text(self.saved, 65536)
        if not isinstance(self.reference, Reference):
            raise ValueError('Expected a retained result reference')


@dataclass(frozen=True, slots=True)
class Enqueued:
    operation: int
    first: int
    next: int
    accepted: v.Position


class Client(QueryHandle):
    def __init__(self, url: str, principal: int, seed_file: Path, connection: v.Connection, result_url: str, *,
                 timeout_ms: int = 5000, native_directory: Path | None = None) -> None:
        config = encode(dict(timeout_ms=timeout_ms, retained=dict(url=v._text(result_url, 2048),
                             connection=connection._wire(principal))))
        super().__init__(url, seed_file, config, native_directory, 'open_retained_result')

    def _call(self, action: object, recovery: bytes = b'') -> dict[str, object]:
        message = encode({'retained': action})
        def send() -> dict[str, object]:
            received = self._api.call('station_unified_query_call', self._handle, message, len(message), recovery=recovery)
            result = v._object(received, 'retained')['retained']
            if not isinstance(result, dict) or len(result) != 1:
                raise IncompatibleNative('Invalid retained query response')
            return result
        return self._worker.call(send)

    def prepare_select(self, queue: str, source: str, sql: str, parameters: tuple[Atom | None, ...],
                         operations: SelectOperations) -> SelectPublication:
        """Compile one named projection using the registered Queue and source declarations."""
        action = dict(queue=v._saved(queue), source=v._saved(source), sql=v._text(sql, 65536),
                      parameters=[None if atom is None else atom_wire(atom) for atom in parameters],
                      operations=operations._wire())
        result = self._call({'prepare_select': action})
        value = v._object(v._object(result, 'selection')['selection'], 'saved slot authority kind')
        access = v._object(value['authority'], 'database schema table')
        reference = Reference(encode(value['slot']).decode(), v._decimal(access['database']),
                              v._decimal(access['schema']), v._decimal(access['table']), value['kind'])
        return SelectPublication(value['saved'], reference)

    def publish_select(self, work: SelectPublication) -> Enqueued:
        recovery = work.saved.encode()
        try:
            result = self._call({'publish_select': work.saved}, recovery)
            receipt = v._object(v._object(result, 'enqueued')['enqueued'], 'append first next accepted observed_ms')
            append = v._object(receipt['append'], 'target operation kind producer rows payload capture')
            first, following = v._decimal(receipt['first'], 0), v._decimal(receipt['next'])
            pos = v._position(receipt['accepted'])
            if (append['kind'] != 'queue' or append['producer'] is not None or append['capture'] is not None
                    or append['rows'] != '1' or following != first + 1 or pos.next_lsn == 0):
                raise IncompatibleNative('Invalid registered Query Queue receipt')
            identity = v._object(append['operation'], 'scope principal operation')
            return Enqueued(v._decimal(identity['operation']), first, following, pos)
        except (IncompatibleNative, ValueError, KeyError, TypeError) as error:
            raise UncertainOperation(recovery=recovery, phase='publish_select') from error

    def _prepare(self, action: object) -> Prepared:
        return Prepared(v._text(v._object(self._call(action), 'prepared')['prepared'], 16384))

    @staticmethod
    def _source(reference: Reference) -> dict[str, object]:
        return dict(kind=reference.kind, authority=dict(database=str(reference.database),
                    schema=str(reference.schema), table=str(reference.object_id)))

    def prepare_read(self, reference: Reference, cursor: Cursor = Cursor()) -> Prepared:
        return self._prepare({'read': dict(slot=v._saved(reference.slot), cursor=cursor._wire(),
                                          **self._source(reference))})

    def prepare_read_pair(self, first: Reference, second: Reference, cursor: Cursor = Cursor()) -> Prepared:
        slot = v._saved(first.slot)
        if slot != v._saved(second.slot):
            raise ValueError('Retained sources refer to different query jobs')
        return self._prepare({'read_pair': dict(slot=slot, cursor=cursor._wire(),
                             sources=[self._source(first), self._source(second)])})

    def prepare_status(self, first: Reference, second: Reference | None = None) -> Prepared:
        slot = v._saved(first.slot)
        sources = [self._source(first)]
        if second is not None:
            if v._saved(second.slot) != slot:
                raise ValueError('Retained sources refer to different query jobs')
            sources.append(self._source(second))
        return self._prepare({'status': dict(slot=slot, sources=sources)})

    def prepare_cancel(self, reference: Reference) -> Prepared:
        return self._prepare({'cancel': dict(slot=v._saved(reference.slot), database=str(reference.database))})

    def send(self, work: Prepared) -> Page | Literal['running', 'complete', 'cancelled', 'rejected']:
        result = self._call({'send': work.data}, work.data.encode())
        if 'phase' in result:
            phase = result['phase']
            if phase == 'running': return 'running'
            if phase == 'rejected': return 'rejected'
            if phase == 'complete': return 'complete'
            if phase == 'cancelled': return 'cancelled'
            raise IncompatibleNative('Invalid retained query phase')
        value = v._object(v._object(result, 'page')['page'], 'cursor basis schema rows total arrow commitments')
        cursor = Cursor._read(value['cursor'])
        if cursor.basis != v._hex(value['basis'], 32, True) or cursor.schema != v._hex(value['schema'], 32, True):
            raise IncompatibleNative('Retained page source changed')
        total = None if value['total'] is None else v._decimal(value['total'], 0)
        if cursor.done != (total is not None) or (total is not None and total != cursor.rows):
            raise IncompatibleNative('Invalid retained terminal count')
        encoded = v._object(value['arrow'], 'base64')['base64']
        if not isinstance(encoded, str) or len(encoded) > 87384:
            raise IncompatibleNative('Invalid retained Arrow length')
        arrow = base64.b64decode(encoded, validate=True)
        members = value['commitments']
        if members is not None and (not isinstance(members, list) or len(members) != 2):
            raise IncompatibleNative('Invalid retained source commitments')
        commitments = tuple(v._hex(member, 32, True) for member in (members or ()))
        return Page(owned_bytes(arrow, 65536), integer(value['rows'], 'rows', minimum=0, maximum=255), total, cursor, commitments)

    def __enter__(self) -> Client: return self
    def __exit__(self, kind: type[BaseException] | None, value: BaseException | None, traceback: TracebackType | None) -> None:
        self.close()
