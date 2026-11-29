"""Bounded, authorized reads of a retained HTTP or gRPC Exchange transcript."""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
import json
from typing import Any, Callable, Iterator, Literal
from transit_client.errors import Busy, Closed, IncompatibleNative
from transit_client.types import integer
from . import catalog_values as v
from .document_changes import _bytes

Policy = Literal['captured', 'require_unredacted']
Call = Callable[[dict[str, object]], Any]


@dataclass(frozen=True, slots=True)
class Reference:
    """An owned capture declaration and its exact terminal chain."""
    _json: str
    chain: str

    def __post_init__(self) -> None:
        if not isinstance(self._json, str) or len(self._json.encode()) > 15 * 1024:
            raise ValueError('Exchange declaration exceeds the replay limit')
        capture = json.loads(self._json)
        if not isinstance(capture, dict): raise ValueError('Expected a capture declaration')
        v._definition(capture.get('definition'))
        v._digest(self.chain)

    @classmethod
    def restore(cls, saved: str) -> Reference:
        if not isinstance(saved, str) or len(saved.encode()) > 16 * 1024:
            raise ValueError('Invalid saved Exchange reference')
        entry = v._object(json.loads(saved), 'capture chain')
        return cls(json.dumps(entry['capture'], separators=(',', ':')), entry['chain'])

    def save(self) -> str:
        return json.dumps(self._wire(), separators=(',', ':'))

    def _wire(self) -> dict[str, Any]:
        return dict(capture=json.loads(self._json), chain=self.chain)


@dataclass(frozen=True, slots=True)
class Coverage:
    members: int
    bytes: int
    chain: str

    @classmethod
    def _read(cls, value: object) -> Coverage:
        obj = v._object(value, 'members bytes chain')
        return cls(integer(obj['members'], 'member count', minimum=0, maximum=0xffffffff),
                   v._decimal(obj['bytes'], 0), v._digest(obj['chain']))


@dataclass(frozen=True, slots=True)
class Member:
    ordinal: int
    protocol: str
    kind: str
    data: bytes


@dataclass(frozen=True, slots=True)
class Completion:
    protocol: str
    status: int
    coverage: Coverage


class Reader:
    def __init__(self, call: Call, reference: Reference, policy: Policy):
        if not isinstance(reference, Reference) or policy not in ('captured', 'require_unredacted'):
            raise ValueError('Expected a replay reference and redaction policy')
        source = reference._wire()
        self._protocol = {1: 'http', 2: 'grpc'}[source['capture']['protocol']]
        self._guard = Lock()
        self._failed = False
        opened = v._object(call({'open': {**source, 'policy': policy}}), 'opened')['opened']
        fields = v._object(opened, 'scope coverage')
        self._scope = str(v._decimal(fields['scope']))
        self._call = call
        self._closed = False
        self._next = 0
        self._size = 0
        self._complete: Completion | None = None
        try:
            self._coverage = Coverage._read(fields['coverage'])
            if self._coverage.chain != reference.chain: raise IncompatibleNative('Exchange chain changed')
        except BaseException:
            self.close()
            raise

    @property
    def coverage(self) -> Coverage: return self._coverage

    @property
    def completion(self) -> Completion | None: return self._complete

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        if not self._guard.acquire(blocking=False):
            raise Busy('Exchange reader is in use')
        try:
            yield
        finally:
            self._guard.release()

    def read(self) -> Member | Completion:
        with self._exclusive():
            if self._closed or self._failed or self._complete is not None:
                raise Closed('Exchange reader closed')
            try:
                return self._read_next()
            except BaseException:
                self._failed = True
                raise

    def _read_next(self) -> Member | Completion:
        kind, value = v._variant(self._call({'next': self._scope}))
        if kind == 'member':
            fields = v._object(value, 'ordinal kind bytes')
            protocol, label = v._variant(fields['kind'])
            ordinal = integer(fields['ordinal'], 'ordinal', minimum=0, maximum=0xffffffff)
            data = _bytes(fields['bytes'])
            if (ordinal != self._next or ordinal >= self.coverage.members or len(data) > 16384 or
                    self._size + len(data) > self.coverage.bytes or protocol != self._protocol or not isinstance(label, str)):
                raise IncompatibleNative('Exchange member differs from the opened transcript')
            self._next += 1
            self._size += len(data)
            return Member(ordinal, protocol, label, data)
        if kind != 'complete': raise IncompatibleNative('Missing Exchange terminal')
        fields = v._object(value, 'coverage terminal')
        protocol, terminal = v._variant(fields['terminal'])
        if (not isinstance(terminal, dict) or protocol != self._protocol or self._next != self.coverage.members or
                self._size != self.coverage.bytes or Coverage._read(fields['coverage']) != self.coverage):
            raise IncompatibleNative('Incomplete Exchange terminal coverage')
        status = integer(terminal['status'], 'terminal status', minimum=200 if protocol == 'http' else 0,
                         maximum=599 if protocol == 'http' else 16)
        self._complete = Completion(protocol, status, self.coverage)
        return self._complete

    def close(self) -> None:
        with self._exclusive():
            if not self._closed:
                if self._call({'close': self._scope}) != {'closed': {}}:
                    raise IncompatibleNative('Missing Exchange cursor closure')
                self._closed = True

    def __enter__(self) -> Reader: return self

    def __exit__(self, *_: object) -> None: self.close()
