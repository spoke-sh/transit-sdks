"""Signed finite Exchange preparation and caller settlement."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Literal

from transit_client.errors import TransitError
from transit_client.types import integer

from . import catalog_values as v
from .document_changes import _binary
from .replay import Coverage, Reference

Protocol = Literal['http', 'grpc']
Reason = Literal['retry', 'redirect', 'reconcile', 'cancel']


@dataclass(frozen=True, slots=True)
class Declaration:
    """The deployment's exact original capture, including its Queue source."""
    _saved: str = field(repr=False)

    def __post_init__(self) -> None:
        data = v._object(json.loads(v._text(self._saved, 16384)), 'definition namespace state stream stream_name id writer pid input protocol caller_protocol endpoint policy deadline_ms limits')
        v._definition(data['definition'])
        for key in ('namespace', 'id', 'pid', 'deadline_ms'): v._decimal(data[key])
        v._decimal(data['writer'], 0)
        for key in ('endpoint', 'policy'): v._digest(data[key])
        limits = v._object(data['limits'], 'segments segment_bytes capture_bytes')
        integer(limits['segments'], 'segments', maximum=0xffffffff)
        integer(limits['segment_bytes'], 'segment bytes', maximum=0xffffffff)
        v._decimal(limits['capture_bytes'])
        if type(data['protocol']) is not int or data['protocol'] not in (1, 2):
            raise ValueError('Expected an HTTP or gRPC capture')
        if data['caller_protocol'] not in ('envelope', 'raw_cast'): raise ValueError('Invalid caller protocol')

    @classmethod
    def restore(cls, saved: str) -> Declaration: return cls(saved)
    def save(self) -> str: return self._saved
    def _wire(self) -> dict[str, Any]:
        value: dict[str, Any] = json.loads(self._saved)
        return value

    @property
    def protocol(self) -> Protocol: return 'http' if self._wire()['protocol'] == 1 else 'grpc'
    @property
    def max_members(self) -> int: return int(self._wire()['limits']['segments'])

    def replay(self, chain: str) -> Reference: return Reference(self._saved, chain)


@dataclass(frozen=True, slots=True)
class Request:
    declaration: Declaration
    route: str = field(repr=False)
    trust_digest: str | None
    metadata: bytes = field(repr=False)
    data: bytes = field(repr=False)

    def __post_init__(self) -> None:
        route = json.loads(v._text(self.route, 65536))
        if not isinstance(route, dict) or not isinstance(route.get('endpoint'), dict): raise ValueError('Invalid Exchange route')
        if route['endpoint'].get('ca_file') is not None: raise ValueError('Use the installed trust digest')
        if self.trust_digest is not None: v._digest(self.trust_digest)
        if not isinstance(self.metadata, bytes) or not 0 < len(self.metadata) <= 8192: raise ValueError('Invalid canonical request metadata')
        if not isinstance(self.data, bytes) or len(self.data) > (65544 if self.declaration.protocol == 'grpc' else 65536):
            raise ValueError('Exchange request exceeds its byte limit')

    def _wire(self, ordinal: int) -> dict[str, Any]:
        ordinal = integer(ordinal, 'member ordinal', minimum=0, maximum=self.declaration.max_members - 1)
        protocol = self.declaration.protocol
        request = {'route': json.loads(self.route), 'metadata': _binary(self.metadata),
                   ('body' if protocol == 'http' else 'batch'): _binary(self.data, 65544)}
        return dict(capture=self.declaration._wire(), ordinal=ordinal, trust_digest=self.trust_digest, request={protocol: request})


def _followup(parent: Request, reason: Reason, child: Request) -> dict[str, object]:
    protocol = parent.declaration.protocol
    if protocol != child.declaration.protocol or reason not in ('retry', 'redirect', 'reconcile', 'cancel'):
        raise ValueError('Invalid Exchange followup')
    if protocol == 'grpc' and reason != 'retry':
        raise ValueError('A gRPC followup requires a retry')
    return dict(followup=dict(parent=parent.declaration._wire(), reason=reason,
                parent_http_route=json.loads(parent.route) if protocol == 'http' else None,
                first=child._wire(0)))


@dataclass(frozen=True, slots=True)
class Lineage:
    """The immutable admission of a child under its original root budget."""
    root: int
    parent: int
    child: int
    ordinal: int
    reason: Reason
    policy: int
    policy_revision: int
    root_digest: str
    parent_digest: str
    child_digest: str
    request_digest: str
    root_input: str

    @classmethod
    def _read(cls, value: object, parent: Declaration, child: Declaration, reason: Reason) -> Lineage:
        row = v._object(v._object(value, 'lineage')['lineage'],
                        'root root_digest root_input parent parent_digest child child_digest ordinal decision')
        decision = v._object(row['decision'], 'reason policy revision context')
        if row['parent'] != parent._wire()['id'] or row['child'] != child._wire()['id'] or decision['reason'] != reason:
            raise ValueError('Foreign Exchange lineage')
        source = v._object(row['root_input'], 'target operation ordinal')
        return cls(v._decimal(row['root']), v._decimal(row['parent']), v._decimal(row['child']),
                   integer(row['ordinal'], 'ordinal', minimum=2, maximum=0xffffffff),
                   reason, v._decimal(decision['policy']), v._decimal(decision['revision']),
                   v._digest(row['root_digest']), v._digest(row['parent_digest']), v._digest(row['child_digest']),
                   v._digest(decision['context']), json.dumps(source, separators=(',', ':')))


@dataclass(frozen=True, slots=True)
class PreparationFailure:
    declaration: str
    proposal: str
    input: str
    diagnostic: dict[str, Any] = field(repr=False)

    @classmethod
    def _read(cls, value: object, original: Declaration) -> PreparationFailure:
        row = v._object(value, 'declaration proposal input diagnostic')
        saved = original._wire()
        diagnostic = v._object(row['diagnostic'], 'version definition code category stage outcome evidence message cause identity location facts actions')
        identity = v._object(diagnostic['identity'], 'domain id realm resource sequence')
        if (diagnostic['version'] != 1 or v._definition(diagnostic['definition']) != v.DEFINITION or
                diagnostic['code'] != 'exchange.preparation_failed' or diagnostic['stage'] != 'prepare' or
                diagnostic['outcome'] != 'not_applicable' or diagnostic['evidence'] != 'domain_status' or
                identity['domain'] != 'exchange' or identity['id'] != saved['id'] or
                row['input'] != saved['input']):
            raise ValueError('Foreign capture preparation evidence')
        return cls(v._digest(row['declaration']), v._digest(row['proposal']),
                   json.dumps(row['input'], separators=(',', ':')), diagnostic)


class PreparationRefused(TransitError):
    """The original validation evidence is durable. Its input still needs settlement."""
    def __init__(self, failure: PreparationFailure) -> None:
        self.failure = failure
        super().__init__('Capture preparation failed validation', phase='prepare',
                         code='exchange.preparation_failed', diagnostic=failure.diagnostic)


@dataclass(frozen=True, slots=True)
class MemberReceipt:
    declaration: str
    ordinal: int
    last: bool

    @classmethod
    def _read(cls, value: object, ordinal: int) -> MemberReceipt:
        entry = v._object(v._object(value, 'prepared')['prepared'], 'declaration ordinal last')
        seen = integer(entry['ordinal'], 'ordinal', minimum=0, maximum=0xffffffff)
        if seen != ordinal: raise ValueError('Receipt belongs to a different request member')
        return cls(v._digest(entry['declaration']), seen, v._boolean(entry['last']))


@dataclass(frozen=True, slots=True)
class Terminal:
    ordinal: int
    kind: int
    code: int


@dataclass(frozen=True, slots=True)
class Outcome:
    declaration: str
    effect: int | None
    attempt: int | None
    disposition: Literal['observed', 'closed_unknown', 'not_dispatched', 'cancelled', 'abandoned']
    coverage: Coverage
    terminal: Terminal | None
    failure_reason: str | None
    failure_prefix: Coverage | None

    @classmethod
    def _read(cls, value: object) -> Outcome:
        row = v._object(v._object(value, 'outcome')['outcome'], 'capture effect attempt disposition coverage terminal failure')
        disposition = row['disposition']
        if disposition not in ('observed', 'closed_unknown', 'not_dispatched', 'cancelled', 'abandoned'): raise ValueError('Invalid Exchange disposition')
        terminal = None
        coverage = Coverage._read(row['coverage'])
        if row['terminal'] is not None:
            raw = v._object(row['terminal'], 'ordinal kind code')
            terminal = Terminal(integer(raw['ordinal'], 'ordinal', minimum=0, maximum=0xffffffff),
                                integer(raw['kind'], 'terminal kind', maximum=0xffffffff),
                                integer(raw['code'], 'terminal code', maximum=0xffffffff))
            if terminal.ordinal + 1 != coverage.members: raise ValueError('Invalid Exchange terminal ordinal')
        if disposition == 'observed' and (terminal is None or row['effect'] is None or row['attempt'] is None):
            raise ValueError('Observed Exchange has incomplete evidence')
        failure = None if row['failure'] is None else v._object(row['failure'], 'cause prefix')
        return cls(v._digest(row['capture']), None if row['effect'] is None else v._decimal(row['effect']),
                   None if row['attempt'] is None else v._decimal(row['attempt']), disposition, coverage, terminal,
                   None if failure is None else v._text(failure['cause']['reason'], 128),
                   None if failure is None else Coverage._read(failure['prefix']))
