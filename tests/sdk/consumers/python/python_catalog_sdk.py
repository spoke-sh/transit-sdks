"""Installed sync/async direct lifecycle, retained SQL and exact fault recovery."""
import asyncio
from dataclasses import replace
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
from transit_client import ResourceRef
from transit_client.errors import TransitError
from transit_station import document_revision as revision, document_changes as changes, catalog as m, document_catalog as docs, document_collection as col, document_source as document_source, logical as l, relational as r


async def resolve(value): return await value if inspect.isawaitable(value) else value


def persist(path, text):
    with path.open('w') as file:
        os.chmod(path, 0o600)
        file.write(text)
        file.flush()
        os.fsync(file.fileno())


async def run(mode, config_file):
    assert 'site-packages' in str(Path(m.__file__).resolve()), m.__file__
    assert 'site-packages' in str(Path(r.__file__).resolve()), r.__file__
    path = Path(config_file)
    config = json.loads(path.read_text()); c = config['connection']; s = c['scope']
    connection = m.Connection(m.Scope(ResourceRef(s['realm'], s['resource']), int(s['catalog'])), c['audience'], int(c['branch']), c['role'])
    cls, query_cls = (m.Client, r.Client) if mode == 'sync' else (m.AsyncClient, r.AsyncClient)
    client = cls(config['url'], c['principal'], Path(config['seed_file']), connection, service_url=config['service_url'], timeout_ms=10000)
    root = path.parent / mode
    root.mkdir(exist_ok=True)
    offset = 0 if mode == 'sync' else 10
    name = 'python_' + mode
    object_id = (1 << 64)-2-offset
    document_name = name + '_docs'
    query = query_cls(config['url'], c['principal'], Path(config['seed_file']), (connection,),
                      r.Options('independent_table_snapshots', 16777216, 16777216, 8388608, 1000, 100000, 2, 100000, 100000, root),
                      service_url=config['service_url'], timeout_ms=10000)
    opened = None
    sources = None
    statement = r.Statement(f'SELECT id FROM {name}', (0,))
    identity = f'{offset+1:032x}'
    write = lambda value: print(json.dumps(dict(status=0, value=value)), flush=True)
    async def compiled(sql, op, object_id=None):
        return await resolve(client.compile_sql(sql, m.Identity(offset+op), object_id))
    async def complete(work):
        persist(root / 'work.json', work.saved.save())
        original = await resolve(client.stage(work.intent))
        persist(root / 'work-reference.json', original.save())
        observed = await resolve(client.admit(original))
        for _ in range(16):
            if observed.state != 'admitted': break
            observed = await resolve(client.execute(original, 32))
        assert observed.state == 'committed', observed
        return observed
    async def settle_document(original):
        status = await resolve(client.document_operation(original, 'admit'))
        for _ in range(16):
            if status.phase == 'complete': return status.resulting
            assert status.phase in ('admitted', 'initializing'), status
            status = await resolve(client.document_operation(original, 'execute'))
        raise AssertionError('Document declaration did not settle')

    async def uncertain(invoke, original):
        try: await resolve(invoke())
        except m.Uncertain as error:
            assert error.original.save() == original.save()
            assert error.recovery == original.save().encode()
            assert error.status == 6 and error.diagnostic['outcome'] == 'unknown'
            assert not error.diagnostic_invalid
        else: raise AssertionError('Accepted lost reply was reported as certain')
    async def merge_versions(base):
        entry = (await resolve(client.lookup_document(document_name))).declaration
        document = base.cut.document
        # Both modes run under the same principal in one installation.
        first_operation = 67000 + 100 * offset
        parents = []
        for index, value in enumerate((b'left', b'right'), 1):
            change = await resolve(client.prepare_document_change(document, 1, index,
                                   changes.OrderedChange((changes.OrderedNode(0, 'string', value=value),))))
            original = client.bind_document_mutation(entry, 0, first_operation + index, change)
            assert (await resolve(client.document_mutation(original))).accepted_revision == index + 1
            read = client.prepare_document_revision(entry, 0, document, index + 1, first_operation + 10 + index,
                                                    max_steps=4096, max_bytes=65536)
            parents.append(await resolve(client.acquire_document_revision(read)))
        left, right = parents
        proposal = changes.VersionedMerge(right.cut, base, right, left)
        merged = await resolve(client.prepare_document_change(document, 1, 3, proposal))
        assert merged.payload.startswith(b'DMERGE01') and merged.lineage.parent_revision == 2
        original = client.bind_document_mutation(entry, 0, first_operation + 20, merged)
        accepted = await resolve(client.document_mutation(original))
        assert accepted.accepted_revision == 4 and accepted.unresolved_conflicts == 1
        for index, pin in enumerate(parents):
            release = client.prepare_document_revision_release(pin, first_operation + 30 + index)
            await resolve(client.release_document_revision(release))
        assert await resolve(client.document_mutation(original, inspect_only=True)) == accepted
        return accepted

    def saved_snapshot(): return m.Snapshot.restore((root / 'snapshot.json').read_text())
    async def open_retained():
        nonlocal opened, sources
        snapshot = saved_snapshot()
        basis = m.Basis.restore((root / 'basis.json').read_text())
        sources = (r.RetainedSource(basis, snapshot),)
        opened = await resolve(query.open_query(identity, statement, sources))
        repeated = await resolve(query.open_query(identity, statement, sources))
        assert opened == repeated and opened.description.sources[0].basis._wire() == basis._wire()
        assert not opened.complete_coverage
        return opened
    try:
        print(json.dumps(dict(ready=True)), flush=True)
        for line in sys.stdin:
            action = json.loads(line)
            if 'close' in action: break
            command = next(iter(action))
            if command == 'prepare':
                assert (await resolve(client.describe())).subject.principal == c['principal']
                await complete(await compiled(f'CREATE TABLE {name} (id BIGINT PRIMARY KEY, payload BINARY)', 1, object_id))
                current = await resolve(client.lookup(name))
                assert current.row_count == 0 and current.basis.object_id == object_id
                document_schema = replace(current.schema, object_id=object_id-400, primary_key=())
                policy = docs.Policy(1, document_schema.columns[0].id, 'versioned', 8, 4, 'utf8_binary')
                limits = docs.Limits(65536, 32, 16, 4096, 262144, 16)
                document, replica = bytes([7]) * 16, bytes([255]) * 16
                text = changes.DocumentDot(replica, 1, 1)
                items = changes.DocumentDot(replica, 1, 2)
                first = changes.DocumentDot(replica, 1, 4)
                causal = changes.CausalChange(replica, 1, (
                    changes.MapEdit('count', changes.DocumentScalar('unsigned', 2**64-1)),
                    changes.MapEdit('text', changes.DocumentScalar('text')),
                    changes.MapEdit('items', changes.DocumentScalar('list')),
                    changes.SequenceInsert(text, changes.DocumentScalar('string', 'é猫')),
                    changes.SequenceInsert(items, changes.DocumentScalar('boolean', False)),
                    changes.ElementSet(items, first, changes.DocumentScalar('boolean', True), (first,)),
                    changes.SpanErase(text, changes.DocumentDot(replica, 1, 3), 0, 2),
                ))
                tree = await resolve(client.prepare_document_change(document, 1, 0, causal))
                assert tree.document == document and tree.payload.startswith(b'DCHANGE1') and tree.operations == 7
                assert tree.lineage.replica == changes.DocumentReplica(replica, 1)
                causal_schema = replace(document_schema, object_id=object_id - 450)
                causal_name = name + '_replicas'
                declaration = await resolve(client.prepare_document(causal_name, m.Identity(object_id - 1700),
                    docs.Create(connection.role, causal_schema, replace(policy, profile='causal_crdt'), limits)))
                causal_entry = await settle_document(declaration)
                empty = await resolve(client.resynchronize_document(causal_entry, 0, document, replica))
                assert empty.replica == replica and empty.head is None and empty.predecessor is None
                original = client.bind_document_mutation(causal_entry, 0, object_id - 1701, tree)
                applied = await resolve(client.document_mutation(original))
                synced = await resolve(client.resynchronize_document(causal_entry, 0, document, replica))
                assert synced.head.state == applied.state and synced.head.revision == applied.accepted_revision
                assert synced.predecessor == revision.Predecessor(c['principal'], 1, 0)
                other = await resolve(client.resynchronize_document(causal_entry, 0, document, b'X' * 16))
                assert other.head == synced.head and other.predecessor is None
                ordered = changes.OrderedChange((changes.OrderedNode(0, 'string', value=b'hello'),))
                tree = await resolve(client.prepare_document_change(document, 1, 0, ordered))
                assert tree.payload.startswith(b'DORDER01') and tree.lineage.profile == 'versioned'
                create_doc = await resolve(client.prepare_document(document_name, m.Identity(object_id-1000),
                                                                   docs.Create(connection.role, document_schema, policy, limits)))
                assert await resolve(client.document_operation(create_doc, 'inspect')) is None
                assert (await resolve(client.preview_document(create_doc))).reason == 'none'
                persist(root / 'document.json', create_doc.save())
                entry = await settle_document(create_doc)
                meta = await resolve(client.lookup_document(document_name))
                assert meta.schema == document_schema and meta.declaration == entry
                assert entry.policy == policy and entry.limits == limits
                acquisition = client.prepare_document_collection(entry, 0, object_id-1300, col.Budget(128, 65536, 4, 8192))
                persist(root / 'collection-request.json', acquisition.save())
                assert await resolve(client.acquire_document_collection(acquisition, inspect_only=True)) is None
                pin = await resolve(client.acquire_document_collection(acquisition))
                assert pin.position.next_lsn >= pin.changed_next_lsn
                cursor = await resolve(client.document_collection_cursor(pin))
                persist(root / 'collection-pin.json', pin.save())
                persist(root / 'collection-cursor.json', cursor.save())
                mutation = client.bind_document_mutation(entry, 0, object_id-1450, tree)
                persist(root / 'tree-mutation.json', mutation.save())
                assert await resolve(client.document_mutation(mutation, inspect_only=True)) is None
                written = await resolve(client.document_mutation(mutation))
                assert written.accepted_revision == 1 and written.unresolved_conflicts == 0 and written.accepted.next_lsn
                read_original = client.prepare_document_revision(entry, 0, document, 1, object_id-1550,
                                                                 max_steps=4096, max_bytes=65536)
                assert await resolve(client.acquire_document_revision(read_original, inspect_only=True)) is None
                point_pin = await resolve(client.acquire_document_revision(read_original))
                assert point_pin.cut.document == document and point_pin.cut.state == written.state
                accepted_change = await resolve(client.accepted_document_change(point_pin))
                assert isinstance(accepted_change, revision.AcceptedMutation)
                assert accepted_change.payload == tree.payload and accepted_change.operation == object_id-1450
                assert accepted_change.principal == c['principal'] and accepted_change.accepted == written.accepted
                persist(root / 'document-revision-pin.json', point_pin.save())
                body = b' ' * document_source.CHUNK_BYTES + b'{"field":42}'
                selection = document_source.Input(b'A'*32, bytes([1+offset])*16, object_id-1400, 0, b'D'*16, 'json',
                    document_source.ParserLimits(len(body),len(body),1,1,64,8,128,1,1,2*len(body)),1,
                    m.Content(len(body),hashlib.sha256(body).hexdigest()),document_source.Budget(4<<20,16<<20,4096))
                original_source = await resolve(client.prepare_document_source(entry, selection))
                persist(root / 'source.json', original_source.save())
                assert await resolve(client.document_source(original_source, inspect_only=True)) is None
                progress = await resolve(client.document_source(original_source))
                assert progress.phase == 'uploading' and progress.ready_bytes == 0
                first = progress.upload(body[:document_source.CHUNK_BYTES])
                persist(root / 'source-step.json', first.save())
                first = document_source.Step.restore((root/'source-step.json').read_text())
                partial = await resolve(client.advance_document_source(first))
                assert partial.ready_bytes == document_source.CHUNK_BYTES
                assert await resolve(client.attach_document_source(original_source, inspect_only=True)) is None
                rows = tuple((m.Assignment(1, l.Present(l.Atom('signed', i))),
                              m.Assignment(2, l.Present(l.Atom('binary', bytes([i])*32768)))) for i in range(9))
                work = await resolve(client.prepare(name, m.Identity(offset+2), m.Mutate(current.basis, m.Insert(rows), ingestion='bulk')))
                assert (await resolve(client.preview(work.intent))).current.row_count == 0
                persist(root / 'intent.json', work.saved.save())
                loaded = await resolve(client.load(m.SavedIntent.restore((root / 'intent.json').read_text())))
                original = await resolve(client.stage(loaded))
                persist(root / 'original.json', original.save())
                assert (await resolve(client.admit(original))).state == 'admitted'
                await uncertain(lambda: client.execute(original, 32), original)
                write(dict(uncertain=True, operation=str(original.operation)))
            elif command == 'recover':
                original = m.Reference.restore((root / 'original.json').read_text())
                observed = await resolve(client.inspect(original))
                assert observed.state == 'committed' and observed.commit.matched == observed.commit.affected == observed.commit.live_rows == 9
                assert await resolve(client.execute(original, 32)) == observed
                current = await resolve(client.lookup(name))
                loaded = docs.Original.restore((root / 'document.json').read_text())
                observed_doc = await resolve(client.document_operation(loaded, 'inspect'))
                assert observed_doc.phase == 'complete' and observed_doc.initialized == 1
                meta = await resolve(client.lookup_document(document_name))
                assert observed_doc.resulting == meta.declaration
                original_pin = col.Acquisition.restore((root / 'collection-request.json').read_text())
                point_pin = revision.Receipt.restore((root / 'document-revision-pin.json').read_text())
                accepted_change = await resolve(client.accepted_document_change(point_pin))
                assert accepted_change.operation == object_id-1450 and accepted_change.payload.startswith(b'DORDER01')
                merged = await merge_versions(point_pin)
                point_release = client.prepare_document_revision_release(point_pin, object_id-1551)
                released_point = await resolve(client.release_document_revision(point_release))
                assert released_point == await resolve(client.release_document_revision(point_release, inspect_only=True))
                try: await resolve(client.accepted_document_change(point_pin))
                except TransitError: pass
                else: raise AssertionError('Released revision disclosed the original change')
                pin = col.Receipt.restore((root / 'collection-pin.json').read_text())
                cursor = col.Cursor.restore((root / 'collection-cursor.json').read_text())
                assert await resolve(client.acquire_document_collection(original_pin, inspect_only=True)) == pin
                page = await resolve(client.document_collection_page(pin, cursor))
                assert not page.heads and page.cursor.coverage.complete and page.cursor.coverage.heads == 0
                assert await resolve(client.document_collection_page(pin, page.cursor)) == page
                staged = document_source.Original.restore((root/'source.json').read_text())
                partial = await resolve(client.document_source(staged, inspect_only=True))
                assert partial.ready_bytes == document_source.CHUNK_BYTES
                progress = await resolve(client.advance_document_source(partial.upload(b'{"field":42}')))
                for _ in range(4):
                    if progress.phase == 'verified': break
                    progress = await resolve(client.advance_document_source(progress.verify(document_source.CHUNK_BYTES,128)))
                assert progress.phase == 'verified'
                try:
                    accepted = await resolve(client.attach_document_source(staged))
                except m.Uncertain as error:
                    assert error.original.save() == staged.save()
                    accepted = await resolve(client.attach_document_source(staged, inspect_only=True))
                    if accepted is None:
                        raise AssertionError(f'Unresolved Document attachment: {error.code}, {error.phase}, {error.diagnostic}') from error
                assert accepted.revision == 1 and accepted.accepted.next_lsn > 0
                latest = await resolve(client.document_source(staged, inspect_only=True))
                assert latest is not None and latest.revision.partition == progress.revision.partition
                assert latest.revision.next_lsn >= progress.revision.next_lsn
                closed_source = await resolve(client.advance_document_source(latest.close()))
                assert closed_source.phase == 'closed'
                assert await resolve(client.attach_document_source(staged, inspect_only=True)) == accepted
                assert await resolve(client.attach_document_source(staged)) == accepted
                assert await resolve(client.document_collection_page(pin, cursor)) == page
                new_pin = await resolve(client.acquire_document_collection(client.prepare_document_collection(
                    meta.declaration, 0, object_id-1401, col.Budget(128,65536,4,8192))))
                new_page = await resolve(client.document_collection_page(new_pin, await resolve(client.document_collection_cursor(new_pin))))
                mutation = changes.Mutation.restore((root / 'tree-mutation.json').read_text())
                written = await resolve(client.document_mutation(mutation, inspect_only=True))
                assert written.accepted_revision == 1 and written == await resolve(client.document_mutation(mutation))
                assert [(head.document, head.state, head.partition) for head in new_page.heads] == [
                    (bytes([7])*16, merged.state, 0), (b'D'*16, accepted.state, 0)]
                assert await resolve(client.release_document_collection(client.prepare_document_collection_release(new_pin,object_id-1402)))
                release = client.prepare_document_collection_release(pin, object_id-1301)
                persist(root / 'collection-release.json', release.save())
                assert await resolve(client.release_document_collection(release, inspect_only=True)) is None
                closed = await resolve(client.release_document_collection(release))
                release = col.Release.restore((root / 'collection-release.json').read_text())
                assert await resolve(client.release_document_collection(release, inspect_only=True)) == closed
                successor = replace(meta.declaration.policy, frequent_path_threshold=16)
                altered = await settle_document(await resolve(client.prepare_document(document_name, m.Identity(object_id-1001),
                    docs.Alter(meta.declaration.interpretation, successor, meta.declaration.limits))))
                assert altered.policy == successor and altered.interpretation.revision == 2
                renamed = await settle_document(await resolve(client.prepare_document(document_name, m.Identity(object_id-1002),
                    docs.Rename(altered.interpretation, document_name + '_old'))))
                assert renamed.interpretation.object == altered.interpretation.object
                assert await resolve(client.lookup_document(document_name)) is None
                retired = await settle_document(await resolve(client.prepare_document(renamed.name, m.Identity(object_id-1003),
                    docs.Drop(renamed.interpretation))))
                assert retired.retired and await resolve(client.lookup_document(renamed.name)) is None
                assert (await resolve(client.document_operation(loaded, 'execute'))) == observed_doc
                acquisition = client.prepare_snapshot(current.basis, current.position, 90000+offset)
                persist(root / 'basis.json', current.basis.save())
                persist(root / 'acquisition.json', acquisition.save())
                await uncertain(lambda: client.acquire_snapshot(acquisition), acquisition)
                write(dict(retention_uncertain=True))
            elif command == 'retained':
                acquisition = m.SnapshotAcquisition.restore((root / 'acquisition.json').read_text())
                status = await resolve(client.snapshot_status(acquisition.owner))
                assert not status.released and status.snapshot
                snapshot = status.snapshot
                persist(root / 'snapshot.json', snapshot.save())
                metadata = await resolve(client.snapshot_metadata(snapshot))
                assert metadata.accepted == acquisition.expected and metadata.row_count == 9
                explained = await resolve(query.explain(statement))
                assert explained.sources[0].basis._wire() == m.Basis.restore((root / 'basis.json').read_text())._wire()
                await open_retained()
                assert opened.cuts[0].position == acquisition.expected
                first = await resolve(query.page(opened.reference, 0))
                assert first.row.cells == (0,) and not first.complete_coverage
                assert await resolve(query.page(opened.reference, 0)) == first
                write(dict(opened=True))
            elif command == 'denied':
                for invoke in (lambda: query.page(opened.reference, int(action[command]['ordinal'])),
                               lambda: query.open_query(identity, statement, sources)):
                    try: await resolve(invoke())
                    except TransitError as error:
                        assert error.status == 4 and error.diagnostic['category'] == 'access', error
                    else: raise AssertionError('Revoked caller disclosed buffered output')
                write(dict(denied=True))
            elif command == 'rows':
                for ordinal in range(9):
                    page = await resolve(query.page(opened.reference, ordinal))
                    assert page.row.cells == (ordinal,) and not page.complete_coverage
                    assert await resolve(query.page(opened.reference, ordinal)) == page
                page = await resolve(query.page(opened.reference, 9))
                assert page.complete_coverage and page.row is None
                assert await resolve(query.page(opened.reference, 9)) == page
                write(dict(rows=9, complete=True))
            elif command == 'retire':
                assert (await resolve(query.page(opened.reference, 9))).complete_coverage
                await resolve(query.close_query(opened.reference))
                unchanged = await complete(await compiled(f'UPDATE {name} SET id = 0 WHERE id = 0', 3))
                assert unchanged.commit.matched == 1 and unchanged.commit.affected == 0
                deleted = await complete(await compiled(f'DELETE FROM {name} WHERE id = 8', 4))
                assert deleted.commit.matched == deleted.commit.affected == 1
                current = await resolve(client.lookup(name))
                reset = await resolve(client.prepare(name, m.Identity(83000+offset), m.Mutate(current.basis, m.Truncate())))
                emptied = await complete(reset)
                assert emptied.commit.matched == emptied.commit.affected == 8 and emptied.commit.live_rows == 0
                repeated = await complete(await compiled(f'TRUNCATE TABLE {name}', 83001))
                assert repeated.commit.matched == repeated.commit.affected == repeated.commit.live_rows == 0
                await complete(await compiled(f'ALTER TABLE {name} ADD COLUMN extra BIGINT', 5))
                await complete(await compiled(f'ALTER TABLE {name} RENAME TO {name}_old', 6))
                await complete(await compiled(f'DROP TABLE {name}_old', 7))
                await complete(await compiled(f'CREATE TABLE {name} (replacement BIGINT)', 8, object_id-1))
                assert (await resolve(client.lookup(name))).basis.object_id == object_id-1
                snapshot = saved_snapshot()
                assert (await resolve(client.snapshot_metadata(snapshot))).row_count == 9
                identity = f'{offset+2:032x}'
                await open_retained()
                write(dict(original=True))
            elif command == 'release':
                await resolve(query.close_query(opened.reference))
                await resolve(query.close_query(opened.reference))
                snapshot = saved_snapshot()
                assert not (await resolve(client.snapshot_status(snapshot.owner))).released
                await uncertain(lambda: client.release_snapshot(snapshot), snapshot)
                write(dict(release_uncertain=True))
            elif command == 'verify':
                snapshot = saved_snapshot()
                assert (await resolve(client.snapshot_status(snapshot.owner))).released
                await resolve(client.release_snapshot(snapshot))
                original = m.Reference.restore((root / 'original.json').read_text())
                assert (await resolve(client.inspect(original))).commit.affected == 9
                loaded = await resolve(client.load(m.SavedIntent.restore((root / 'intent.json').read_text())))
                assert loaded.operation == original.operation
                assert (await resolve(client.lookup(name))).basis.object_id == object_id-1
                listing = await resolve(client.tables())
                assert listing.consistency == 'independent'
                write(dict(recovered=True))
            elif command == 'history_begin':
                key = client.prepare_history_key(bytes([67])*32, (92000+offset).to_bytes(16, 'big'))
                selection = client.prepare_history_selection(92000+offset)
                step = client.prepare_history_step(selection, 1, name)
                persist(root / 'history-step.json', step.save())
                selection = await resolve(client.select_history(step))
                original = client.prepare_history_acquisition(selection, key)
                persist(root / 'history-acquisition.json', original.save())
                await uncertain(lambda: client.acquire_history(original), original)
                write(dict(history_uncertain=True))
            elif command == 'history_recover':
                original = m.HistoryAcquisition.restore((root / 'history-acquisition.json').read_text())
                status = await resolve(client.inspect_history(original.key))
                assert status.intent.operation == 92000+offset
                for _ in range(16):
                    if status.phase == 'published': break
                    status = await resolve(client.advance_history(original.key))
                assert status.phase == 'published' and status.basis.consistency == 'single_partition'
                assert (await resolve(client.acquire_history(original))).basis == status.basis
                retained = status.basis.snapshot
                persist(root / 'history-snapshot.json', retained.save())
                source = await resolve(client.historical_source(retained, object_id))
                assert source.row_count == 9 and len(source.schema.columns) == 2
                coverage = await resolve(client.historical_coverage(retained, object_id))
                assert coverage.total_rows == 9 and coverage.definition.rows == 9 and coverage.next is None
                locations = await resolve(client.historical_coverage(retained, object_id, 'locations'))
                assert len(locations.locations) == 8 and locations.next is not None
                saved_cursor = m.HistoryCoverageCursor.restore(locations.next.save())
                ending = await resolve(client.historical_coverage(retained, object_id, 'locations', saved_cursor))
                assert len(ending.locations) == 1 and ending.next is None
                assert ending.logical == source.binding.definition
                write(dict(published=True))
            elif command == 'history_denied':
                retained = m.HistoricalSnapshot.restore((root / 'history-snapshot.json').read_text())
                for invoke in (lambda: client.historical_source(retained, object_id), lambda: client.historical_tables(retained, 1)):
                    try: await resolve(invoke())
                    except TransitError as error:
                        assert error.status == 4 and not isinstance(error, m.Uncertain), error
                    else: raise AssertionError('Revoked caller disclosed historical metadata')
                write(dict(denied=True))
            elif command == 'history_inspect':
                retained = m.HistoricalSnapshot.restore((root / 'history-snapshot.json').read_text())
                assert await resolve(client.historical_lookup(retained, 1, name)) == object_id
                source = await resolve(client.historical_source(retained, object_id))
                assert source.row_count == 9 and len(source.schema.columns) == 2
                coverage = await resolve(client.historical_coverage(retained, object_id))
                assert coverage.total_rows == 9 and coverage.definition.rows == 9 and coverage.next is None
                locations = await resolve(client.historical_coverage(retained, object_id, 'locations'))
                assert len(locations.locations) == 8 and locations.next is not None
                saved_cursor = m.HistoryCoverageCursor.restore(locations.next.save())
                ending = await resolve(client.historical_coverage(retained, object_id, 'locations', saved_cursor))
                assert len(ending.locations) == 1 and ending.next is None
                assert ending.logical == source.binding.definition
                page = await resolve(client.historical_tables(retained, 1))
                assert len(page.entries) == 1 and page.next is None and page.entries[0].name == name
                assert page.entries[0].definition == source.binding.definition
                assert page.basis.snapshot == retained and page.basis.source_count == 1
                write(dict(original=True))
            elif command == 'history_release':
                retained = m.HistoricalSnapshot.restore((root / 'history-snapshot.json').read_text())
                assert (await resolve(client.historical_source(retained, object_id))).row_count == 9
                original = m.HistoryAcquisition.restore((root / 'history-acquisition.json').read_text())
                control = client.prepare_history_control(original.key, 'release')
                persist(root / 'history-control.json', control.save())
                await uncertain(lambda: client.resume_history_control(control), control)
                write(dict(history_release_uncertain=True))
            elif command == 'history_finish':
                control = m.HistoryControl.restore((root / 'history-control.json').read_text())
                status = await resolve(client.inspect_history(control.key))
                assert status.phase in ('releasing', 'released')
                for _ in range(16):
                    if status.phase == 'released': break
                    status = await resolve(client.advance_history(control.key))
                assert status.phase == 'released'
                assert (await resolve(client.resume_history_control(control))).phase == 'released'
                retained = m.HistoricalSnapshot.restore((root / 'history-snapshot.json').read_text())
                assert status.basis.snapshot == retained
                try: await resolve(client.historical_source(retained, object_id))
                except TransitError as error: assert not isinstance(error, m.Uncertain)
                else: raise AssertionError('Released history remained readable')
                write(dict(released=True))
            else: raise AssertionError(f'Unknown proof phase: {command}')
    finally:
        await resolve(query.close())
        await resolve(client.close())
    print(json.dumps(dict(closed=True)), flush=True)


if __name__ == '__main__': asyncio.run(run(*sys.argv[1:]))
