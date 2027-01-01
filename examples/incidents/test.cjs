// Run from any folder with Node.js 18+.
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const cli = require.resolve('./incident-check.cjs');
function run(kind, input, code) {
  const p = spawnSync(process.execPath,[cli,kind],{input:JSON.stringify(input),encoding:'utf8'});
  assert.equal(p.status,code,p.stderr);
  if (code === 2) { assert.equal(p.stdout,''); return; }
  assert(!p.stdout.includes('private-'));
  const result=JSON.parse(p.stdout);
  assert.equal(result.retry_authorized,false);
  return result.counts;
}
assert.deepEqual(run('missing',['private-a\nprivate-b\nprivate-c','private-b\nprivate-c','private-c'],1),
                 {no_send:1,no_receipt:1,matched:1});
assert.deepEqual(run('missing',['a','a','a'],0),{matched:1});
assert.deepEqual(run('missing',['a','','a'],1),{receipt_only:1});
assert.deepEqual(run('duplicate',['private-x,a,r1\nprivate-x,b,r1'],1),{shared_write:1});
assert.deepEqual(run('duplicate',['private-x,a,r1\nprivate-x,b,r2'],1),{multiple_writes:1});
assert.deepEqual(run('duplicate',['o,a,r\no,a,r'],1),{replayed_row:1});
assert.deepEqual(run('duplicate',['o\ta\t'],1),{incomplete:1});
assert.deepEqual(run('duplicate',['o,a,\no,a,r'],0),{single_write:1});
run('duplicate',['o,x'],2);
function gap(t) {return ['2026-12-01T12:00:00Z','2026-12-01T12:'+t+'Z','300','660'];}
assert.deepEqual(run('heartbeat',gap('05:00'),0),{within:1});
assert.deepEqual(run('heartbeat',gap('10:59'),1),{late:1});
assert.deepEqual(run('heartbeat',gap('11:00'),1),{open_gap:1});
run('heartbeat',gap('10:60'),2);
console.log('13 checks passed');
