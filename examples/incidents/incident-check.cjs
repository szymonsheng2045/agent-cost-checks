// MIT. A2A Crucible incident checks v1.0. No IO, identifiers stay out of results.
const samples = {
  missing: ['job-001\njob-002\njob-003', 'job-002\njob-003', 'job-003'],
  duplicate: [
    'operationId,attemptId,effectId\nseat-A,first,ticket-1\nseat-A,retry,ticket-2\nseat-B,first,ticket-3\nseat-B,retry,ticket-3',
  ],
  heartbeat: [
    '2026-12-01T12:00:00Z\n2026-12-01T12:05:00Z\n2026-12-01T12:17:30Z',
    '2026-12-01T12:28:30Z',
    '300',
    '660',
  ],
};
function requireThat(ok, why) {
  if (!ok) throw new Error(why);
}
function lines(text, preserveTabs = false) {
  const all = text.replace(/^\uFEFF/, '').split(/\r\n?|\n/);
  if (!all[all.length - 1].trim()) all.pop();
  requireThat(all.length <= 10000, 'Use up to 10,000 rows per input.');
  return all.map((s, i) => [preserveTabs ? s : s.trim(), i + 1]).filter(([s]) => s.trim().length);
}
function id(s, i) {
  const v = s.replace(/^"([^"]*)"$/, '$1');
  requireThat(
    /^[^\s",\u0000-\u001f\u007f]{1,160}$/u.test(v),
    'Check the ID on line ' + i + '. Use one simple ID per field, up to 160 characters.',
  );
  return v;
}
function missing([accepted, sent, receipts]) {
  const lists = [accepted, sent, receipts].map((x) => {
    const rows = new Map();
    for (const [line, i] of lines(x)) {
      const k = id(line, i);
      if (!rows.has(k)) rows.set(k, []);
      rows.get(k).push(i);
    }
    return rows;
  });
  const [a, b, c] = lists;
  requireThat(a.size, 'Add accepted task IDs from an independent source.');
  const rows = [];
  for (const k of new Set([...a.keys(), ...b.keys(), ...c.keys()])) {
    const expected = a.get(k) || [],
      dispatch = b.get(k) || [],
      received = c.get(k) || [];
    const state = !expected.length
      ? 'outside_batch'
      : !dispatch.length
        ? received.length
          ? 'receipt_only'
          : 'no_send'
        : !received.length
          ? 'no_receipt'
          : 'matched';
    rows.push({
      expected,
      dispatch,
      received,
      state,
      repeated: [expected, dispatch, received].some((x) => x.length > 1),
    });
  }
  return rows;
}
function duplicate([input]) {
  const data = lines(input, true);
  const header = ['operationId', 'attemptId', 'effectId'];
  const rows = new Map();
  for (const [s, i] of data) {
    const cells = s.split(s.includes('\t') ? '\t' : ',').map((x) => x.trim().replace(/^"([^"]*)"$/, '$1'));
    if (i === data[0][1] && cells.length === 3 && cells.join(',') === header.join(',')) continue;
    requireThat(
      cells.length === 3,
      'Line ' + i + ' needs three fields. Leave the last field empty if you lack a result ID.',
    );
    requireThat(!cells.some((v) => v.includes('"')), 'Unsupported quoting on line ' + i + '.');
    requireThat(
      cells[0] !== 'operationId' && cells[1] !== 'attemptId',
      'Check column order or remove the duplicate header on line ' + i + '.',
    );
    const [op, attempt, effect] = cells.map((x, n) => (n === 2 && !x ? '' : id(x, i)));
    if (!rows.has(op)) rows.set(op, { source: [], byAttempt: new Map(), effects: new Set() });
    const row = rows.get(op);
    row.source.push(i);
    if (!row.byAttempt.has(attempt)) row.byAttempt.set(attempt, new Set());
    row.byAttempt.get(attempt).add(effect);
    if (effect) row.effects.add(effect);
  }
  requireThat(rows.size, 'Add at least one operation with an attempt ID.');
  return Array.from(rows.values(), (r) => {
    const effects = r.effects.size,
      attempts = r.byAttempt.size;
    const groups = Array.from(r.byAttempt.values());
    const unresolved = groups.filter((x) => x.size === 1 && x.has('')).length;
    const repeated = r.source.length - groups.reduce((n, x) => n + x.size, 0);
    const state =
      effects > 1
        ? 'multiple_writes'
        : unresolved
          ? 'incomplete'
          : attempts > 1
            ? 'shared_write'
            : repeated
              ? 'replayed_row'
              : 'single_write';
    return { source: r.source, attempts, effects, unresolved, repeated, state };
  });
}
function stamp(s, line) {
  requireThat(
    /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s),
    'Use UTC timestamps such as 2026-12-01T12:00:00Z at ' + line + '.',
  );
  const t = Date.parse(s);
  requireThat(
    Number.isFinite(t) && new Date(t).toISOString().replace('.000', '') === s,
    'Invalid date at ' + line + '.',
  );
  return t / 1000;
}
function heartbeat([events, end, hz, timeout]) {
  const period = Number(hz),
    limit = Number(timeout);
  requireThat(
    [hz, timeout].every((x) => /^[1-9]\d{0,6}$/.test(x)) &&
      period <= 86400 &&
      limit >= period &&
      limit <= 604800,
    'Use whole seconds. Interval 1–86400, timeout at least one interval and at most 604800.',
  );
  const cutoff = stamp(end.trim(), 'check time');
  const beats = lines(events).map(([s, i]) => ({ at: stamp(s, 'line ' + i), i }));
  requireThat(
    beats.length,
    'A monitor that never checked in has no last heartbeat. Verify enrollment first.',
  );
  return beats.map(({ at, i }, n) => {
    const next = beats[n + 1],
      gap = (next ? next.at : cutoff) - at;
    requireThat(
      next ? gap > 0 : gap >= 0,
      'Check line ' + i + '. Use increasing times and a check time at or after the last beat.',
    );
    const state = gap >= limit ? (next ? 'closed_gap' : 'open_gap') : gap > period ? 'late' : 'within';
    return {
      line: i,
      until: next ? next.i : null,
      seconds: gap,
      thresholdUTC: new Date((at + limit) * 1000).toISOString().replace('.000', ''),
      state,
    };
  });
}
function inspect(kind, values) {
  requireThat(
    Object.hasOwn(samples, kind) &&
      Array.isArray(values) &&
      values.length === samples[kind].length &&
      values.every((s) => typeof s === 'string' && s.length <= 500000),
    'Invalid input shape or size. Limit each field to 500,000 characters.',
  );
  const rows = { missing, duplicate, heartbeat }[kind](values);
  const counts = {};
  for (const r of rows) counts[r.state] = (counts[r.state] || 0) + 1;
  const review = rows.filter(
    (r) => !['matched', 'single_write', 'within'].includes(r.state) || r.repeated,
  ).length;
  return { version: '1.0', kind, review, total: rows.length, counts, rows, retry_authorized: false };
}
module.exports = { inspect, samples };

// Run locally with Node.js 18+. Example: node incident-check.cjs duplicate --demo
if (require.main === module) {
 const [kind, option, extra] = process.argv.slice(2);
 try {
  if (!Object.hasOwn(samples,kind)||extra||!['--demo','--template',undefined].includes(option)) throw Error('Use missing, duplicate or heartbeat. Read a JSON array from stdin, or add --demo or --template.');
  if (option==='--template') console.log(JSON.stringify(samples[kind],null,2));
  else {
   let fields = samples[kind];
   if (!option) {
    const bytes=Buffer.alloc(8000001);
    const fs=require('node:fs');
    let n=0, size=0;
    while(n<bytes.length&&(size=fs.readSync(0,bytes,n,bytes.length-n,null)))n+=size;
    if(n>=bytes.length) throw Error('Input too large.');
    try{fields=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes.subarray(0,n)));}
    catch {throw Error('Expected a UTF-8 JSON array. Use --template to see its shape.');}
   }
   const result=inspect(kind,fields);
   console.log(JSON.stringify({...result,example: !!option},null,2));
   process.exitCode=result.review?1:0;
  }
 } catch(e) {console.error(e.message); process.exitCode=2;}
}
