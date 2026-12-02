'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { convertBest } = require('../scripts/weave_layout');
const { preserveMetadata } = require('../scripts/weave_metadata');
const { recognizeSignalPath } = require('../scripts/signal_flow');

// Run after bootstrap, or pass the Weave CLI directory as an argument.
const cli = process.argv[2] || JSON.parse(fs.readFileSync(path.join(__dirname,'../.ltspice-codex-config.json'))).weave_dir;
const core = require(path.resolve(cli,'core.js'));
const { compare } = require(path.resolve(cli,'verify.js'));
const options = { core, compare, preserveMetadata };
const filter = [
  '* Follower Sallen-Key, arbitrary names and reversed passive card order',
  'V4 sig 0 AC 1', 'V1 vcc 0 12', 'V2 vee 0 -12',
  'RA k sig 5k', 'RB b k 8k', 'CA out k 2n', 'CB 0 b 3n',
  'X9 b out vcc vee out LT1001', '.ac dec 10 1 1meg', '.end',
].join('\n');
const stages = [
  '* Two passive sections', '* @stage Drive: V1 RX CX', '* @stage Load: RY CY',
  'V1 in 0 AC 1', 'RX in mid 1k', 'CX mid 0 1n', 'RY mid out 1k', 'CY out 0 2n',
  '.ac dec 10 1 1meg', '.end',
].join('\n');

async function main() {
  const plan = recognizeSignalPath(filter,core);
  assert.equal(plan.filters[0].op.name,'X9');
  const result = await convertBest(filter,options);
  assert.equal(result.selected.options.signal_flow,true);
  assert.deepEqual(compare(filter,result.asc),[]);
  assert.match(result.asc,/;Sallen-Key low-pass/);
  const ina = [
    '* INA followed by the same filter; source devices and symbol pins are deliberately reordered',
    'V7 plus 0 AC 1','V6 minus 0 0','V1 vcc 0 12','V2 vee 0 -12',
    'X15 p m vcc vee sig LT1001','X22 plus a vcc vee oa LT1001','X03 minus b2 vcc vee ob LT1001',
    'R41 a oa 17k','R42 ob b2 17k','Rx9 b2 a 3.3k',
    'Ri1 p oa 12k','Ri2 ob m 12k','Rp 0 p 24k','Rf sig m 24k',
    ...filter.split('\n').slice(4),
  ].join('\n');
  const chain = await convertBest(ina,options);
  assert.equal(chain.selected.options.signal_flow,true);
  const positions = Object.fromEntries(chain.selected.stages.map(s => [s.instance,s.output]));
  assert.equal(positions.X22[0],positions.X03[0]);
  assert.ok(positions.X22[1] < positions.X03[1]);
  assert.ok(positions.X22[0] < positions.X15[0] && positions.X15[0] < positions.X9[0]);
  assert.deepEqual(compare(ina,chain.asc),[]);
  const additional = filter.replace('X9 b out','Rextra k vcc 100k\nX9 b out');
  assert.equal(recognizeSignalPath(additional,core),null);
  const fallback = await convertBest(additional,options);
  assert.equal(fallback.status,'PASS');
  assert.equal(fallback.selected.options.signal_flow,undefined);
  const grouped = await convertBest(stages,options);
  assert.equal(grouped.selected.options.declared_stages,true);
  assert.ok(grouped.selected.stages[0].right < grouped.selected.stages[1].left);
  assert.deepEqual(compare(stages,grouped.asc),[]);
  assert.equal(grouped.asc.match(/!\.ac /g).length,1);
  assert.match(grouped.asc,/;Drive/);
  const malformed = await convertBest(stages.replace('RY CY','RX CY'),options);
  assert.equal(malformed.status,'PASS');
  assert.equal(malformed.selected.options.declared_stages,undefined);
  assert.match(malformed.attempts.at(-1).error,/Duplicate stage/);
  console.log('Signal-flow, grouped stages and fallback checks passed');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
