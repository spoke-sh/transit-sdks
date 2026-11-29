import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { Credential, TransitError, UnknownOutcome } from '@transit/client';
import { behavior, capture, catalog, prepareGrpc, prepareHttp } from '@transit/station';

const [phase, url, base] = process.argv.slice(2);
const load = async (key) => JSON.parse(await readFile(base + '.' + key, 'utf8'));
const binding = behavior.Binding.restore(await readFile(base + '.binding', 'utf8'));
const proposal = await load('proposal');
const original = capture.Declaration.restore(JSON.stringify(proposal.capture));
const isHttp = Object.hasOwn(proposal.request, 'http');
const connection = binding.connection;
const framed = (bytes) => {
  const result = [];
  while (bytes.length) {
    const n = bytes.readUInt32LE();
    assert(n <= bytes.length - 4);
    result.push(bytes.subarray(4, 4+n));
    bytes = bytes.subarray(4+n);
  }
  return result;
};
let principal = Number(binding.principal);
let seed = base + '.seed';
if (phase === 'replay') {
  const observed = await load('replay');
  assert.notEqual(observed.connection.principal, principal);
  principal = observed.connection.principal;
  seed = base + '.reader-seed';
  await writeFile(seed, '2f'.repeat(32), { flag:'wx', mode:0o600 });
}
const client = await catalog.Client.open({url,profile:'native_v1',timeoutMs:10000},
  new Credential(connection.scope.resource.realm,principal,seed), connection);
const rejected = (error) => error instanceof TransitError && !(error instanceof UnknownOutcome);
try {
  if (phase === 'attempts') {
    await client.createCapture(original);
    await client.configureCaptureAttempts(original, 2);
  } else if (phase === 'followup') {
    const rpc = proposal.request.grpc;
    const route = rpc.route;
    const scope = route.scope;
    const method = {path:scope.method, shape:scope.shape, descriptorDigest:Buffer.from(scope.descriptor_digest, 'hex')};
    const metadata = [{name:'authorization', value:{kind:'secret',binding:'peer',version:1n}},
      {name:'x-original-bin', value:{kind:'literal',bytes:Uint8Array.of(0,255,128)}},
      {name:'idempotency-key', value:{kind:'literal',bytes:Buffer.from('original-application-key')}}];
    const batch = Buffer.from(rpc.batch.base64, 'base64');
    const prepared = await prepareGrpc(connection.scope.resource, BigInt(proposal.capture.namespace), {method,metadata},
      framed(batch.subarray(8)), {endpointRevision:BigInt(route.revision),reconcileBeforeMs:Number(proposal.capture.deadline_ms)});
    assert.deepEqual(Buffer.from(prepared.metadata), Buffer.from(rpc.metadata.base64, 'base64'));
    const request = d => new capture.Request(d, JSON.stringify(route), proposal.trust_digest, prepared);
    const parent = request(original);
    const child = request(capture.Declaration.restore(JSON.stringify(await load('child'))));
    const link = await client.followupCapture(parent, 'retry', child);
    assert.equal(link.ordinal, 2);
    assert.equal(link.root, link.parent);
    assert.notEqual(link.root, link.child);
    assert.deepEqual(await client.followupCapture(parent, 'retry', child), link);
  } else if (phase === 'replay') {
    const observed = await load('replay');
    assert.deepEqual(observed.capture, proposal.capture);
    await assert.rejects(client.openReplay(original.replay('fe'.repeat(32))), rejected);
    const reader = await client.openReplay(original.replay(observed.chain));
    try {
      const expected = framed(await readFile(base + '.expected'));
      const fragments = [];
      let messages = 0;
      for (let i = 0; i < reader.coverage.members; ++i) {
        const member = await reader.read();
        assert.equal(member.kind, 'member');
        assert.equal(member.ordinal, i);
        const part = isHttp ? member.part.http : member.part.grpc;
        assert(part);
        if (isHttp && part === 'request_head') assert(Buffer.from(member.data).includes('{{secrets.peer@1}}'));
        if (part === 'response_body') fragments.push(member.data);
        if (part === 'response_message') ++messages;
      }
      const terminal = await reader.read();
      assert.equal(terminal.kind, 'complete');
      assert.equal(terminal.status, Number(await readFile(base + '.status', 'utf8')));
      assert.deepEqual(terminal.coverage, reader.coverage);
      assert.equal(messages,isHttp ? 0 : expected.length);
      assert.deepEqual(Buffer.concat(fragments), Buffer.concat(expected));
    } finally { await reader.close(); }
  } else {
    assert(['prepare','complete'].includes(phase));
    if (phase === 'prepare') {
      const input = isHttp ? proposal.request.http : proposal.request.grpc;
      let prepared;
      if (isHttp) {
        const body = Buffer.from(input.body.base64, 'base64');
        prepared = await prepareHttp(connection.scope.resource, BigInt(proposal.capture.namespace), {
          method:'POST', target:[{kind:'literal',value:'/committed'}],
          headers:[{name:'Authorization',value:[{kind:'literal',value:'Bearer '},{kind:'secret',binding:'peer',version:1n}]}]
        }, body, {endpointRevision:BigInt(input.route.revision),reconcileBeforeMs:Number(proposal.capture.deadline_ms)});
        assert.deepEqual(Buffer.from(prepared.body),body);
        assert.deepEqual(Buffer.from(prepared.metadata),Buffer.from(input.metadata.base64,'base64'));
      } else {
        const batch = Buffer.from(input.batch.base64,'base64');
        assert.equal(batch.toString('ascii', 0, 4), 'GRB1');
        const messages = framed(batch.subarray(8));
        assert.equal(messages.length,batch.readUInt32LE(4));
        const method = input.route.scope;
        prepared = await prepareGrpc(connection.scope.resource, BigInt(proposal.capture.namespace), {
          method: { path: method.method, shape: method.shape, descriptorDigest: Buffer.from(method.descriptor_digest, 'hex') },
          metadata: [{name:'authorization',value:{kind:'secret',binding:'peer',version:1n}},
                     {name:'x-original-bin',value:{kind:'literal',bytes:Uint8Array.of(0,255,128)}}]
        }, messages, {endpointRevision:BigInt(input.route.revision),reconcileBeforeMs:Number(proposal.capture.deadline_ms)});
        assert.deepEqual(Buffer.from(prepared.batch),batch);
        assert.deepEqual(Buffer.from(prepared.metadata),Buffer.from(input.metadata.base64,'base64'));
      }
      const request = new capture.Request(original, JSON.stringify(input.route),proposal.trust_digest,prepared);
      await client.createCapture(original);
      const foreign = new capture.Request(original,JSON.stringify(input.route),'fe'.repeat(32),prepared);
      await assert.rejects(client.prepareCaptureMember(foreign,0),rejected);
      let complete = false;
      let declaration;
      for (let ordinal=0; ordinal < original.maxMembers; ++ordinal) {
        const receipt = await client.prepareCaptureMember(request,ordinal);
        assert.deepEqual(await client.prepareCaptureMember(request,ordinal),receipt);
        declaration ??= receipt.declaration;
        assert.equal(declaration,receipt.declaration);
        if (receipt.last) { complete = true; break; }
      }
      assert(complete);
    }
    const session = await client.bindBehavior(binding);
    let callbacks = 0;
    async function handle(turn) {
      ++callbacks;
      if (phase === 'prepare') {
        if (isHttp) {
          for (const name of ['one','two','three','four','five'])
            await turn.put(new TextEncoder().encode(name),new Uint8Array(1024).fill(255));
        }
        await turn.freezeRequest(original);
        await turn.journal(Buffer.from('capture request'));
      } else {
        const outcome = await turn.completeCaller(original);
        assert(outcome.disposition === 'observed' && outcome.effect > 0n && outcome.attempt > 0n);
        assert.equal(outcome.coverage.chain,(await load('replay')).chain);
        if (isHttp) await turn.put(new TextEncoder().encode('http-result'),new TextEncoder().encode('observed'));
        assert.equal(outcome.terminal.code,Number(await readFile(base + '.status','utf8'))+(isHttp ? 0 : 1));
      }
    }
    let result = await session.step(handle);
    for (let n=0; n<16 && result === 'recovering'; ++n) result = await session.step(handle);
    assert.equal(result,'committed');
    assert.equal(callbacks,1);
  }
} finally { await client.close(); }
