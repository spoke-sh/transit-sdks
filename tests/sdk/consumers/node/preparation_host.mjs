import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {Credential} from '@transit/client';
import {behavior, capture, catalog} from '@transit/station';

const [phase, url, base] = process.argv.slice(2);
const binding = behavior.Binding.restore(await readFile(base + '.binding', 'utf8'));
const targets = await Promise.all(['http','grpc'].map(async p =>
  capture.Declaration.restore(await readFile(base + '.' + p + '.capture', 'utf8'))));
const connection = binding.connection;
const client = await catalog.Client.open({url, profile:'native_v1', timeoutMs:30000},
  new Credential(connection.scope.resource.realm, Number(binding.principal), base + '.seed'), connection);
try {
  const failures = [];
  for (const target of targets) {
    const failure = await client.preparationFailure(target);
    assert(failure);
    assert.deepEqual(JSON.parse(failure.input), target.wire().input);
    assert.equal(failure.diagnostic.cause, target.protocol === 'http' ? 'InvalidHttpRequest' : 'InvalidGrpcBatch');
    assert(failure.diagnostic.facts.some(f => f?.field === 'supplied_value' && f.value.unsigned === '3'));
    failures.push(failure);
  }
  if (phase === 'complete') {
    const session = await client.bindBehavior(binding);
    let step = 'recovering';
    for (let i=0; i<16 && step === 'recovering'; i++) {
      step = await session.step(async turn => {
        for (const [i,target] of targets.entries()) assert.deepEqual(await turn.completePreparation(target),failures[i]);
        await turn.put(Buffer.from('handled'),Buffer.from('not_dispatched'));
      });
    }
    assert.equal(step,'committed');
  } else assert(['refuse','verify'].includes(phase));
} finally { await client.close(); }
