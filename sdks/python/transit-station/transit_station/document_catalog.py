"""Typed declarations and saved originals for database-owned Document collections."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Callable, Literal, TypeAlias

from transit_client._native import encode
from transit_client.types import integer
from . import catalog_values as v


@dataclass(frozen=True, slots=True)
class Policy:
    partitions: int
    key_column: int | None
    profile: Literal['versioned', 'causal_crdt']
    frequent_path_threshold: int
    max_shredded_columns: int
    default_collation: Literal['utf8_binary', 'ascii_ci', 'ebcdic_cp037']
    max_age_ms: int | None = None
    merge_window_revisions: int | None = None
    representation: Literal['tree', 'sql_row'] = 'tree'

    def _wire(self) -> dict[str, Any]:
        def wide(value: int | None) -> str | None:
            return None if value is None else str(v._wide(value))
        return dict(partitioning=dict(count=integer(self.partitions, 'partitions', maximum=0xffffffff),
                                      key_column=wide(self.key_column), hash='sha256_64'),
                    representation=v._one_of(self.representation, ('tree', 'sql_row')),
                    profile=v._one_of(self.profile, ('versioned', 'causal_crdt')),
                    shredding=dict(frequent_path_threshold=integer(self.frequent_path_threshold, 'frequent path threshold', maximum=4096),
                                   max_shredded_columns=integer(self.max_shredded_columns, 'shredded columns', maximum=256),
                                   default_collation=v._one_of(self.default_collation, ('utf8_binary', 'ascii_ci', 'ebcdic_cp037'))),
                    retention=dict(max_age_ms=wide(self.max_age_ms), merge_window_revisions=wide(self.merge_window_revisions)))

    @classmethod
    def _decode(cls, value: object) -> Policy:
        obj = v._object(value, 'partitioning representation profile shredding retention')
        part = v._object(obj['partitioning'], 'count key_column hash')
        shred = v._object(obj['shredding'], 'frequent_path_threshold max_shredded_columns default_collation')
        retain = v._object(obj['retention'], 'max_age_ms merge_window_revisions')
        result = cls(part['count'], None if part['key_column'] is None else v._decimal(part['key_column']), obj['profile'],
                     shred['frequent_path_threshold'], shred['max_shredded_columns'], shred['default_collation'],
                     None if retain['max_age_ms'] is None else v._decimal(retain['max_age_ms']),
                     None if retain['merge_window_revisions'] is None else v._decimal(retain['merge_window_revisions']), obj['representation'])
        if result._wire() != value: raise ValueError('Invalid Document policy')
        return result


@dataclass(frozen=True, slots=True)
class Limits:
    change_bytes: int
    operations_per_change: int
    path_depth: int
    read_steps: int
    read_bytes: int
    unresolved_conflicts: int

    def _wire(self) -> dict[str, int]:
        return {key: integer(getattr(self, key), key, maximum=0xffff if key in
                             ('operations_per_change', 'path_depth', 'unresolved_conflicts') else 0xffffffff)
                for key in self.__slots__}


@dataclass(frozen=True, slots=True)
class Create:
    owner: int
    schema: v.Schema
    policy: Policy
    limits: Limits

    def _wire(self) -> dict[str, Any]:
        return dict(create=dict(owner=integer(self.owner, 'owner', minimum=0), schema=self.schema._wire(),
                                configuration=self.policy._wire(), limits=self.limits._wire()))


@dataclass(frozen=True, slots=True)
class Alter:
    expected: v.Interpretation
    policy: Policy
    limits: Limits

    def _wire(self) -> dict[str, Any]:
        return dict(alter=dict(expected=_basis(self.expected), configuration=self.policy._wire(), limits=self.limits._wire()))


def _basis(value: v.Interpretation) -> object:
    return dict(object=value.object._wire(), revision=str(v._wide(value.revision)), digest=v._digest(value.digest))


@dataclass(frozen=True, slots=True)
class Rename:
    expected: v.Interpretation
    name: str

    def _wire(self) -> dict[str, Any]:
        return dict(rename=dict(expected=_basis(self.expected), name=v._name(self.name)))


@dataclass(frozen=True, slots=True)
class Drop:
    expected: v.Interpretation

    def _wire(self) -> dict[str, Any]:
        return dict(drop=_basis(self.expected))


Change = Create | Alter | Rename | Drop
Command: TypeAlias = Literal['admit', 'inspect', 'execute', 'cancel']


@dataclass(frozen=True, slots=True)
class Original(v._Saved):
    """Persist before admission. Loading an original performs no network operation."""

    @classmethod
    def restore(cls, saved: str) -> Original: return cls(saved)

    def _validate(self, value: Any) -> None:
        obj = v._object(value, 'definition connection binding original')
        v._definition(obj['definition'])
        connection, principal = v._connection(obj['connection'])
        binding = v._binding(obj['binding'])
        if binding['action'] not in ('create', 'alter', 'rename', 'drop') or binding['expected_data'] is not None:
            raise ValueError('Expected a Document declaration')
        if (binding['identity']['principal'] != principal or binding['identity']['scope'] != connection.scope._wire() or
            binding['target']['branch'] != str(connection.branch)):
            raise ValueError('Foreign Document original')
        body = v._object(obj['original'], 'base64')['base64']
        text = v._text(body, v.LIMITS['catalog_action_bytes'])
        if base64.b64encode(base64.b64decode(text, validate=True)).decode() != text:
            raise ValueError('Noncanonical Document original')

    def _check(self, connection: v.Connection, principal: int) -> dict[str, Any]:
        obj: dict[str, Any] = self._wire()
        if obj['connection'] != connection._wire(principal): raise ValueError('Foreign Document connection')
        return obj


@dataclass(frozen=True, slots=True)
class Declaration:
    namespace: int
    name: str
    authorization: int
    interpretation: v.Interpretation
    policy: Policy
    limits: Limits
    retired: bool
    first_partition: int

    @classmethod
    def _decode(cls, value: object) -> Declaration:
        obj = v._object(value, 'namespace name authorization stored seed initialization first_partition')
        stored = v._object(obj['stored'], 'declaration content retired')
        decl = v._object(stored['declaration'], 'definition interpretation schema configuration limits')
        v._definition(decl['definition'])
        basis = v._interpretation(decl['interpretation'])
        if v._content(stored['content']).sha256 != basis.digest: raise ValueError('Changed Document definition')
        v._content(decl['schema'])
        seed = v._object(obj['seed'], 'declaration content retired')
        initial = v._object(seed['declaration'], 'definition interpretation schema configuration limits')
        v._definition(initial['definition'])
        v._content(initial['schema'])
        first = v._interpretation(initial['interpretation'])
        identity = v._object(obj['initialization'], 'scope principal operation')
        integer(identity['principal'], 'initialization principal', minimum=0)
        v._decimal(identity['operation'])
        if (first.object != basis.object or first.revision != 1 or seed['retired'] is not False or
            v._content(seed['content']).sha256 != first.digest or
            identity['scope'] != basis.object.scope._wire() or initial['configuration']['partitioning'] != decl['configuration']['partitioning']):
            raise ValueError('Changed Document genesis')
        policy = Policy._decode(decl['configuration'])
        genesis_policy = Policy._decode(initial['configuration'])
        Limits(**v._object(initial['limits'], ' '.join(Limits.__slots__)))._wire()
        if (genesis_policy.representation != policy.representation or genesis_policy.profile != policy.profile or genesis_policy.default_collation != policy.default_collation or
            (basis.revision == 1 and seed != stored)):
            raise ValueError('Incompatible Document declaration')
        limits = Limits(**v._object(decl['limits'], ' '.join(Limits.__slots__)))
        limits._wire()
        first_partition = v._decimal(obj['first_partition'])
        v._wide(first_partition + policy.partitions - 1)
        return cls(integer(obj['namespace'], 'namespace'), v._name(obj['name']), integer(obj['authorization'], 'authorization'),
                   basis, policy, limits, v._boolean(stored['retired']), first_partition)


@dataclass(frozen=True, slots=True)
class Metadata:
    declaration: Declaration
    schema: v.Schema


@dataclass(frozen=True, slots=True)
class Operation:
    phase: str
    reason: str
    position: v.Position
    partition_count: int
    initialized: int
    resulting: Declaration | None

    @classmethod
    def _decode(cls, value: object, saved: Original) -> Operation:
        obj = v._object(value, 'binding intent namespace name owner position phase reason first_partition partition_count initialized resulting')
        if obj['binding'] != saved._wire()['binding']: raise ValueError('Changed Document operation')
        phase = v._one_of(obj['phase'], ('admitted', 'initializing', 'complete', 'rejected', 'cancelled'))
        reason = v._one_of(obj['reason'], ('none', 'name_conflict', 'object_conflict', 'stale_definition', 'dependency'))
        count = integer(obj['partition_count'], 'partition count', minimum=0, maximum=0xffffffff)
        initialized = integer(obj['initialized'], 'initialized partitions', minimum=0, maximum=count)
        result = None if obj['resulting'] is None else Declaration._decode(obj['resulting'])
        namespace = integer(obj['namespace'], 'namespace')
        name = v._name(obj['name'])
        first_partition = v._decimal(obj['first_partition'], 0)
        action = obj['binding']['action']
        v._content(obj['intent'])
        if obj['owner'] is not None: integer(obj['owner'], 'owner', minimum=0)
        if ((obj['owner'] is None) == (action == 'create') or (reason != 'none') != (phase == 'rejected') or
            (count == 0) != (first_partition == 0) or (count == 0 and phase != 'rejected') or
            (action != 'create' and initialized != 0) or (phase == 'admitted' and (initialized != 0 or result is not None)) or
            (phase == 'complete' and (result is None or (action == 'create' and initialized != count))) or
            (phase == 'initializing' and (result is None or action != 'create' or initialized == count))):
            raise ValueError('Invalid Document progress')
        if result is not None and (result.interpretation.object._wire() != obj['binding']['target'] or result.name != name or
                                   result.namespace != namespace or result.first_partition != first_partition or
                                   result.policy.partitions != count or (phase == 'complete' and result.retired != (action == 'drop'))):
            raise ValueError('Changed Document object')
        return cls(phase, reason, v._position(obj['position']), count, initialized, result)


def prepare(connection: v.Connection, principal: int, name: str, identity: v.Identity, change: Change) -> tuple[dict[str, object], Callable[[object], Original]]:
    action = change._wire()
    def decode(value: object) -> Original:
        saved = Original.restore(encode(value).decode())
        obj = saved._check(connection, principal)['binding']
        expected = None if isinstance(change, Create) else _basis(change.expected)
        target = change.schema.object_id if isinstance(change, Create) else change.expected.object.object_id
        if (obj['identity']['operation'] != str(identity.operation) or obj['action'] not in action or
            obj['expected_definition'] != expected or obj['target']['object'] != str(target)):
            raise ValueError('Changed prepared Document identity')
        return saved
    return dict(prepare=dict(definition=v.DEFINITION, namespace=identity.namespace, name=v._name(name),
                             operation=str(identity.operation), action=action)), decode


@dataclass(frozen=True, slots=True)
class Preview:
    position: v.Position
    current: Declaration | None
    reason: str

    @classmethod
    def _decode(cls, value: object, saved: Original) -> Preview:
        obj = v._object(value, 'binding position current reason')
        if obj['binding'] != saved._wire()['binding']: raise ValueError('Changed Document preview')
        current = None if obj['current'] is None else Declaration._decode(obj['current'])
        return cls(v._position(obj['position']), current, v._one_of(obj['reason'], ('none', 'name_conflict', 'object_conflict', 'stale_definition', 'dependency')))
