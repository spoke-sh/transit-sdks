"""Prepare, stage and attach exact source bytes to a declared Document partition."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
from typing import Any, Literal, Self

from transit_client._native import encode
from transit_client.types import integer, owned_bytes
from . import catalog_values as v
from . import document_catalog as catalog
from . import document_collection as collection


Format = Literal['json', 'xml', 'mime']
CHUNK_BYTES = 64 * 1024


def _encode(value: object) -> str:
    return encode(value).decode()


def _content(value: v.Content) -> dict[str, str]:
    return dict(bytes=str(v._wide(value.bytes)), sha256=v._digest(value.sha256))


@dataclass(frozen=True, slots=True)
class ParserLimits:
    input_bytes: int
    expanded_bytes: int
    expansion_ratio: int
    parts: int
    nodes: int
    depth: int
    token_bytes: int
    attributes: int
    diagnostics: int
    work: int

    def _wire(self) -> dict[str, int | str]:
        return {key: str(v._wide(getattr(self, key))) if key in ('input_bytes', 'expanded_bytes', 'nodes', 'work')
                else integer(getattr(self, key), key, maximum=0xffffffff) for key in self.__slots__}


@dataclass(frozen=True, slots=True)
class Budget:
    retained_bytes: int
    work_bytes: int
    work_pages: int


@dataclass(frozen=True, slots=True)
class Input:
    account: bytes
    token: bytes
    operation: int
    partition: int
    document: bytes
    format: Format
    parser_limits: ParserLimits
    part: int
    content: v.Content
    budget: Budget
    expected: collection.Head | None = None

    def _wire(self, declaration: catalog.Declaration) -> dict[str, Any]:
        if declaration.retired or declaration.policy.profile != 'versioned':
            raise ValueError('Expected a live versioned Document')
        target = dict(partition=dict(definition=v.DEFINITION, interpretation=catalog._basis(declaration.interpretation),
                                     partition=integer(self.partition, 'partition', minimum=0, maximum=declaration.policy.partitions-1)),
                      document=collection._nonzero(self.document.hex(), 16).hex())
        expected = None
        if self.expected is not None:
            head = self.expected
            if (head.partition != self.partition or head.document != self.document or head.interpretation != declaration.interpretation or
                head.deleted_revision is not None):
                raise ValueError('Foreign or deleted Document head')
            expected = dict(target=target, merge_epoch=str(v._wide(head.merge_epoch)), retained_from=str(v._wide(head.retained_from)),
                            accepted_revision=str(v._wide(head.revision)), state=_content(head.state), accepted=head.accepted._wire())
        return dict(definition=v.DEFINITION, namespace=declaration.namespace, target=target, operation=str(v._wide(self.operation)),
                    account=collection._nonzero(self.account.hex(), 32).hex(), token=v._hex(self.token.hex(), 16, True).hex(),
                    kind='replace' if expected is not None else 'create', expected=expected, format=v._one_of(self.format, ('json','xml','mime')),
                    parser_limits=self.parser_limits._wire(), part=integer(self.part,'part',maximum=0xffffffff),
                    content=_content(self.content), budget_bytes=str(v._wide(self.budget.retained_bytes)),
                    limits=dict(work_bytes=str(v._wide(self.budget.work_bytes)),work_pages=str(v._wide(self.budget.work_pages))))


class Original(v._Saved):
    """Save before reservation. The shared client has sealed the parser and attachment identities."""
    @classmethod
    def restore(cls, saved: str) -> Self: return cls(saved)

    def _validate(self, value: Any) -> None:
        prepared = v._object(value, 'descriptor attachment')
        d = v._object(prepared['descriptor'], 'key operation namespace target kind expected profile part source budget limits')
        a = v._object(prepared['attachment'], 'key operation descriptor')
        key = v._object(d['key'], 'definition connection account token')
        v._definition(key['definition'])
        connection, principal = v._connection(key['connection'])
        collection._nonzero(key['account'], 32)
        v._hex(key['token'], 16, True)
        collection._owner(d['operation'], connection, principal)
        target = v._object(d['target'], 'partition document')
        basis, _ = collection._partition(target['partition'])
        collection._nonzero(target['document'], 16)
        if basis.object.scope != connection.scope or basis.object.branch != connection.branch:
            raise ValueError('Foreign Document source target')
        profile = v._object(d['profile'], 'definition format revision grammar schema segmenter encoding framing key_collation value_collation limits digest')
        v._definition(profile['definition'])
        fmt = v._one_of(profile['format'], ('json','xml','mime'))
        collection._nonzero(profile['digest'], 32)
        v._content(profile['grammar'])
        raw = v._object(profile['limits'], ' '.join(ParserLimits.__slots__))
        limits = ParserLimits(**{k: v._decimal(x) if k in ('input_bytes','expanded_bytes','nodes','work') else x for k,x in raw.items()})
        if (limits._wire() != raw or profile['framing'] != 'single' or profile['revision'] != '1' or
            profile['encoding'] != ('binary' if fmt == 'mime' else 'utf8') or profile['schema'] is not None or
            profile['segmenter'] is not None or profile['key_collation'] != ('ascii_ci' if fmt == 'mime' else 'utf8_binary') or
            profile['value_collation'] != 'utf8_binary' or v._content(d['source']).bytes > limits.input_bytes):
            raise ValueError('Invalid Document source profile')
        v._decimal(d['namespace'])
        integer(d['part'], 'part', maximum=0xffffffff)
        budget = v._object(d['budget'], 'limits bytes')
        account_limits = v._object(budget['limits'], 'operations bytes pending')
        v._decimal(account_limits['operations'])
        v._decimal(account_limits['pending'])
        if not 512 <= v._decimal(budget['bytes']) <= v._decimal(account_limits['bytes']):
            raise ValueError('Invalid retained source budget')
        for item in v._object(d['limits'], 'work_bytes work_pages').values(): v._decimal(item)
        kind = v._one_of(d['kind'], ('create','replace'))
        if kind == 'replace':
            cut = v._object(d['expected'], 'target merge_epoch retained_from accepted_revision state accepted')
            if cut['target'] != target or v._decimal(cut['retained_from']) > v._decimal(cut['accepted_revision']):
                raise ValueError('Foreign Document replacement cut')
            v._decimal(cut['merge_epoch'])
            v._content(cut['state'])
            if not v._position(cut['accepted']).next_lsn: raise ValueError('Invalid Document cut position')
        elif d['expected'] is not None: raise ValueError('Unexpected Document create basis')
        if a['key'] != key or a['operation'] != d['operation']:
            raise ValueError('Changed Document attachment identity')
        collection._nonzero(a['descriptor'], 32)

    def _checked(self, connection: v.Connection, principal: int) -> dict[str, Any]:
        prepared = v._object(self._wire(), 'descriptor attachment')
        if prepared['descriptor']['key']['connection'] != connection._wire(principal):
            raise ValueError('Foreign Document source connection')
        return prepared


def prepared(request: dict[str, Any], value: object, connection: v.Connection, principal: int) -> Original:
    original = Original(_encode(value))
    d = original._checked(connection, principal)['descriptor']
    key, profile = d['key'], d['profile']
    if (str(request['namespace']) != d['namespace'] or any(request[k] != d[k] for k in ('target','kind','expected','part','limits')) or
        d['source'] != request['content'] or request['account'] != key['account'] or request['token'] != key['token'] or
        d['operation']['operation'] != request['operation'] or d['budget']['bytes'] != request['budget_bytes'] or
        request['format'] != profile['format'] or request['parser_limits'] != profile['limits']):
        raise ValueError('Changed prepared Document source')
    return original


@dataclass(frozen=True, slots=True)
class Progress:
    original: Original
    revision: v.Position
    phase: str
    ready_bytes: int
    charged_bytes: int
    work_bytes: int
    work_pages: int

    def _control(self) -> dict[str, Any]:
        return dict(key=self.original._wire()['descriptor']['key'], expected=self.revision._wire())

    def upload(self, payload: bytes) -> Step:
        if self.phase != 'uploading': raise ValueError('Source is not accepting bytes')
        data = owned_bytes(payload, CHUNK_BYTES)
        return Step._make(self.original, dict(upload=dict(control=self._control(),
            chunk=dict(offset=str(self.ready_bytes), content=dict(bytes=str(len(data)), sha256=hashlib.sha256(data).hexdigest())),
            payload=dict(base64=base64.b64encode(data).decode()))))

    def verify(self, byte_budget: int, page_budget: int) -> Step:
        return Step._make(self.original, dict(verify=dict(control=self._control(), budget=dict(bytes=byte_budget,pages=page_budget))))

    def close(self) -> Step: return Step._make(self.original, dict(close=self._control()))


class Step(v._Saved):
    """One revision-checked step. Keep the original bytes across a lost reply."""
    @classmethod
    def restore(cls, saved: str) -> Self: return cls(saved)

    @classmethod
    def _make(cls, original: Original, action: dict[str, Any]) -> Self:
        return cls(_encode(dict(original=original._wire(), action=action)))

    def _validate(self, value: Any) -> None:
        raw = v._object(value, 'original action')
        original = Original(_encode(raw['original']))
        descriptor = original._wire()['descriptor']
        kind, body = v._variant(raw['action'])
        if kind == 'close': control = body
        elif kind == 'verify':
            control = v._object(body, 'control budget')['control']
            limits = v._object(body['budget'], 'bytes pages')
            integer(limits['bytes'],'verification bytes',maximum=4*1024*1024)
            integer(limits['pages'],'verification pages',maximum=0xffffffff)
        elif kind == 'upload':
            control = v._object(body, 'control chunk payload')['control']
            chunk = v._object(body['chunk'], 'offset content')
            offset, content = v._decimal(chunk['offset'],0), v._content(chunk['content'])
            total = v._content(descriptor['source']).bytes
            text = v._text(v._object(body['payload'],'base64')['base64'], ((CHUNK_BYTES+2)//3)*4)
            data = base64.b64decode(text, validate=True)
            if (offset % CHUNK_BYTES or content.bytes != min(CHUNK_BYTES, total-offset) or
                len(data) != content.bytes or hashlib.sha256(data).hexdigest() != content.sha256 or base64.b64encode(data).decode() != text):
                raise ValueError('Invalid Document source chunk')
        else: raise ValueError('Unexpected Document source step')
        if (v._object(control, 'key expected')['key'] != descriptor['key'] or
            not v._position(control['expected']).next_lsn): raise ValueError('Foreign Document source step')

    @property
    def original(self) -> Original: return Original(_encode(self._wire()['original']))


def progress(original: Original, result: object, *, inspect: bool = False) -> Progress | None:
    raw = v._object(result, 'observation')['observation']
    if inspect and raw is None: return None
    obs = v._object(raw, 'entry descriptor staged charged_bytes work_bytes work_pages')
    d = original._wire()['descriptor']
    entry = v._object(obs['entry'], 'id revision target expected phase ready_bytes source_bytes')
    phase = v._one_of(entry['phase'], ('reserved','uploading','verified','failed','closed'))
    revision = v._position(entry['revision'])
    ready, total = v._decimal(entry['ready_bytes'],0), v._decimal(entry['source_bytes'])
    if (obs['descriptor'] != d or entry['target'] != d['target'] or entry['expected'] != d['expected'] or
        v._decimal(entry['id']) < 2 or not revision.next_lsn or ready > total or total != v._content(d['source']).bytes or
        (phase == 'verified' and ready != total)):
        raise ValueError('Changed Document source progress')
    return Progress(original, revision, phase, ready, v._decimal(obs['charged_bytes'],0),
                    v._decimal(obs['work_bytes'],0), v._decimal(obs['work_pages'],0))


@dataclass(frozen=True, slots=True)
class Attachment:
    original: Original
    revision: int
    state: v.Content
    accepted: v.Position


def attached(original: Original, result: object, *, inspect: bool) -> Attachment | None:
    value = v._object(v._object(result, 'attachment')['attachment'], 'descriptor result')
    d = original._wire()['descriptor']
    if value['descriptor'] != d: raise ValueError('Foreign Document source receipt')
    receipt = collection.result(value['result'], 'original')
    if inspect and receipt is None: return None
    obj = v._object(receipt, 'mutation accepted_revision state unresolved_conflicts accepted')
    mutation = v._object(obj['mutation'], 'target operation lineage operations payload')
    lineage = v._object(mutation['lineage'], 'profile merge_epoch base_revision parent_revision raw_span replica')
    expected = d['expected']
    revision = v._decimal(obj['accepted_revision'])
    position = v._position(obj['accepted'])
    if (mutation['target'] != d['target'] or mutation['operation'] != d['operation'] or mutation['operations'] != 1 or
        lineage != dict(profile='versioned',merge_epoch=expected['merge_epoch'] if expected else '1',
                        base_revision=expected['accepted_revision'] if expected else '0',parent_revision=None,raw_span=None,replica=None)
        or revision <= v._decimal(lineage['base_revision'],0) or not position.next_lsn):
        raise ValueError('Changed Document source mutation')
    v._content(mutation['payload'])
    integer(obj['unresolved_conflicts'],'unresolved conflicts',minimum=0,maximum=65535)
    return Attachment(original, revision, v._content(obj['state']), position)
