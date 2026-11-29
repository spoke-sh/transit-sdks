import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { Credential, TurnExpired } from '@transit/client';
import { behavior, catalog } from '@transit/station';

const [caseName, url, seed, file] = process.argv.slice(2);
const binding = behavior.Binding.restore(await readFile(file, 'utf8'));
const saved = binding.save();
assert.equal(behavior.Binding.restore(saved).save(), saved);
const connection = binding.connection;
const client = await catalog.Client.open({url, profile:'native_v1',timeoutMs:10000},
    new Credential(connection.scope.resource.realm, Number(binding.principal), seed), connection);
try {
  const session = await client.bindBehavior(binding);
  assert.equal((await session.inspect()).completed, 0n);
  const expected = caseName === 'large' ? new Uint8Array(1024).fill(255) : Uint8Array.from({length:128}, (_,i)=>(i*31+7)%256);
  const encoder = new TextEncoder();
  const handled = [];
  const failure = new Error("deliberate callback failure");
  async function handle(turn) {
    handled.push(turn);
    assert.equal(turn.input.kind, 'cast');
    assert.deepEqual(turn.input.body, expected);
    assert.equal(await turn.get(encoder.encode('value')), undefined);
    for (const key of (caseName==='large' ? ['value','two','three','four','five','six'] : ['value']))
      await turn.put(encoder.encode(key),expected);
    assert.deepEqual(await turn.get(encoder.encode('value')), expected);
    if (caseName==='dispatch') process.exit(86);
    const field = {name:'id',type:{kind:'int64'},nullable:false,optional:false};
    const atom = {kind:'signed',value:42n};
    const cell = {state:'value',value:{kind:'atom',atom}};
    assert.equal(await turn.readTable([{field,cell}]), undefined);
    await turn.table('INSERT INTO '+binding.tableName+' (id) VALUES ($1)',[{type:field.type,atom}]);
    const row=await turn.readTable([{field,cell}]);
    assert.equal(row.length,1);
    assert.deepEqual(row[0].cell,cell);
    assert.deepEqual(row[0].field.type,field.type);
    if (['decision','exception'].includes(caseName)) {
      for (const byte of [13,14]) {
        const id = new Uint8Array(16).fill(byte);
        assert.equal(await turn.documentHead(id), undefined);
        await turn.changeDocument(id, 1n, 0n, {kind:'causal', replica:new Uint8Array(16).fill(42),
          sequence:1n, edits:[{field:'status',value:{kind:'string',value:'handled'}}]});
        const head = await turn.documentHead(id);
        assert.equal(head.revision, 1n);
        assert.equal(head.deletedRevision, undefined);
        if (byte === 14) {
          await turn.deleteDocument(head);
          assert.equal((await turn.documentHead(id)).deletedRevision, 2n);
        }
      }
    }
    await turn.journal(encoder.encode('handled'));
    await turn.emit(expected);
    if (['exception', 'stop'].includes(caseName)) throw failure;
    if (caseName === 'poison')
      await assert.rejects(turn.get(new Uint8Array(1025)), e => e.code === 'TablePayloadTooLarge');
  }
  let result='recovering';
  try {
    for (let i=0; result==='recovering' && i<16; ++i) result=await session.step(handle, caseName==='stop' ? 'stop' : 'block_input');
  } catch (e) {
    if (caseName === 'stop' && e instanceof behavior.Uncertain) {
      assert.equal(e.binding.save(),binding.save());
      assert.equal(e.claimTurn,handled[0].input.claimTurn);
      assert(e.cause instanceof AggregateError && e.cause.errors.includes(failure));
    } else {
      assert(['exception','stop'].includes(caseName));
      assert.equal(e,failure);
    }
  }
  assert.equal(handled.length,1);
  const progress = await session.inspect();
  if (['exception','stop','poison'].includes(caseName)) {
    assert.equal(progress.completed,0n);
    if (caseName==='stop') assert(progress.pending);
    else assert(progress.blocked);
    if (caseName==='poison') assert.equal(result,'blocked');
  } else {
    assert.equal(result,'committed');
    assert.equal(progress.completed,1n);
  }
  if (caseName === 'large') {
    const first = await session.releaseInput(handled[0].input.claimTurn);
    assert.deepEqual(await session.releaseInput(handled[0].input.claimTurn), first);
  }
  await assert.rejects(async () => handled[0].put(encoder.encode('late'),expected),TurnExpired);
} finally { await client.close(); }
