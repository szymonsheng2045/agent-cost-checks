// MIT. Isolated local Redis and two disposable worker processes.
const assert = require('node:assert/strict');
const { fork, spawn, spawnSync } = require('node:child_process');
const { mkdtempSync, existsSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const { DatabaseSync } = require('node:sqlite');
const { Queue, Worker } = require('bullmq');
const { inspect } = require('../incidents/incident-check.cjs');

function init(path) {
  const db = new DatabaseSync(path);
  db.exec('PRAGMA synchronous=FULL; CREATE TABLE attempts(id TEXT PRIMARY KEY, effect TEXT); CREATE TABLE ledger(id TEXT PRIMARY KEY); CREATE TABLE a2a_events(seq INTEGER PRIMARY KEY, data TEXT NOT NULL);');
  db.close();
}
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const waitFor = async (predicate, label) => {
  const by = Date.now() + 15000;
  while (Date.now() < by) {
    if (await predicate()) return;
    await sleep(50);
  }
  throw Error('Timed out: ' + label);
};
function connection(socket) {
  return { path: socket, maxRetriesPerRequest: null, retryStrategy: () => null };
}
function record(db, row) {
  db.prepare('INSERT INTO a2a_events(data) VALUES (?)').run(JSON.stringify(row));
}
function work() {
  const [socket, name, file, mode, stage] = process.argv.slice(3);
  const db = new DatabaseSync(file);
  db.exec('PRAGMA synchronous=FULL; PRAGMA busy_timeout=5000;');
  const worker = new Worker(name, async job => {
    const base = { scope: 'local-fixture', messageId: job.id, attemptId: stage };
    const effect = mode === 'stable' ? 'reservation-A' : 'reservation-' + stage;
    record(db, {...base, kind:'send', operationId:'reservation-A'});
    db.exec('BEGIN IMMEDIATE');
    db.prepare('INSERT OR IGNORE INTO ledger(id) VALUES (?)').run(effect);
    db.prepare('INSERT INTO attempts(id,effect) VALUES (?,?)').run(stage,effect);
    db.exec('COMMIT');
    // The first worker dies after a durable write and before saving a receipt
    // or completing the Redis job. The parent waits for the IPC receipt.
    if (stage === 'first') {
      process.send({ committed: true });
      await new Promise(() => {});
    }
    record(db, {...base, kind:'receipt', state:'COMPLETED', taskId:'result-' + stage,effectId:effect});
    return { effect };
  }, { connection:connection(socket), lockDuration:1000, stalledInterval:300, maxStalledCount:1 });
  worker.on('error', err => { process.stderr.write(String(err.message)); process.exit(2); });
  worker.on('completed', async () => {
    await worker.close();
    db.close();
    process.send({ completed:true }, () => process.disconnect());
  });
}
async function childMessage(child, label) {
  return await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('Timed out: '+label)),15000);
    child.once('message', m => {clearTimeout(timer); resolve(m);});
    child.once('exit', code => {clearTimeout(timer); reject(Error(label+' worker exited: '+code));});
  });
}

async function experiment(socket, root, mode) {
  const file = join(root,mode+'.sqlite');
  init(file);
  const name = 'probe-'+mode;
  const queue = new Queue(name,{connection:connection(socket)});
  const children = [];
  try {
    const job = await queue.add('synthetic-reservation',{}, {jobId:'logical-job',attempts:1});
    const first = fork(__filename,['child',socket,name,file,mode,'first']);
    children.push(first);
    assert.deepEqual(await childMessage(first,'commit'),{committed:true});
    const firstExit = once(first,'exit');
    first.kill('SIGKILL');
    await firstExit;
    const second = fork(__filename,['child',socket,name,file,mode,'retry']);
    children.push(second);
    const completed = await childMessage(second,'recovered');
    assert.deepEqual(completed,{completed:true});
    await waitFor(async () => await job.getState() === 'completed','job completed');
    const db = new DatabaseSync(file,{readOnly:true});
    try {
      const attempts = db.prepare('SELECT id,effect FROM attempts ORDER BY id').all();
      const writes = db.prepare('SELECT COUNT(*) AS n FROM ledger').get().n;
      const journal = db.prepare('SELECT data FROM a2a_events ORDER BY seq').all().map(x=>JSON.parse(x.data));
      const csv = ['operationId,attemptId,effectId', ...attempts.map(a=>'reservation-A,'+a.id+','+a.effect)].join('\n');
      const summary = inspect('duplicate',[csv]);
      assert.equal(attempts.length,2); assert.equal(writes,mode==='stable'?1:2);
      assert.equal(journal.filter(x=>x.kind==='send').length,2);
      assert.equal(journal.filter(x=>x.kind==='receipt').length,1);
      assert.deepEqual(summary.counts,mode==='stable'?{shared_write:1}:{multiple_writes:1});
      const report = spawnSync(process.env.PYTHON || 'python3',
        [join(__dirname,'../../check.py'),'reconcile','--journal',file,'--require-operations'], {encoding:'utf8'});
      assert.equal(report.status,1,JSON.stringify(report));
      const audit = JSON.parse(report.stdout);
      assert.equal(audit.unresolved,1);
      return { key:mode, redisJobId:job.id, completed:true, attempts:attempts.length, writes, journalReceipts:1,
        duplicate:summary.counts, journalUnresolved:audit.unresolved };
    } finally { db.close(); }
  } finally { for (const child of children) if (child.exitCode===null && child.signalCode===null) child.kill(); await queue.close(); }
}
async function main() {
  const root = mkdtempSync(join(tmpdir(),'a2a-bq-'));
  const socket = join(root,'redis.sock');
  const redis = spawn('redis-server',['--port','0','--unixsocket',socket,'--unixsocketperm','700','--save','','--appendonly','no','--dir',root],{stdio:'ignore'});
  try {
    await waitFor(()=>existsSync(socket),'private Redis socket');
    for (const mode of ['per-attempt','stable']) console.log(JSON.stringify(await experiment(socket,root,mode)));
  } finally {
    const end = once(redis,'exit');
    if(redis.exitCode===null && redis.signalCode===null) { redis.kill('SIGTERM');await end; }
    rmSync(root,{recursive:true,force:true});
  }
}
if(process.argv[2]==='child') work();
else main().catch(e=>{console.error(e);process.exitCode=1;});
