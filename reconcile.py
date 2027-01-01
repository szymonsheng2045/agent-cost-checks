"""Offline, attempt-level A2A reconciliation. Only source positions leave the checker."""
import csv
import io
import json

from operation_audit import audit

LIMIT = 8 * 1024 * 1024
FIELDS = ('kind', 'scope', 'messageId', 'attemptId', 'taskId', 'state', 'contextId', 'replyId')
ALIASES = {'operation_id': 'operationId', 'effect_id': 'effectId',
           'message_id': 'messageId', 'attempt_id': 'attemptId',
           'task_id': 'taskId', 'context_id': 'contextId', 'reply_id': 'replyId'}
TERMINAL = {'COMPLETED', 'CANCELED', 'FAILED', 'REJECTED', 'REPLIED'}
STATES = TERMINAL | {'SUBMITTED', 'WORKING', 'INPUT_REQUIRED', 'AUTH_REQUIRED'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), 'duplicate key')
    return data


def identifier(value):
    return (isinstance(value, str) and 0 < len(value) <= 512 and value.strip() == value
            and not any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in value))


def normalize(raw, loc):
    require(isinstance(raw, dict), f'{loc}: expected object')
    r = {ALIASES.get(k, k): v for k, v in raw.items()}
    require(len(r) == len(raw), f'{loc}: ambiguous fields')
    if 'event' in r:
        event = r['event']
        require(isinstance(event, dict) and len(event) == 1 and
                not any(k in r for k in FIELDS[4:]), f'{loc}: ambiguous event')
        k, v = next(iter(event.items()))
        require(isinstance(v, dict), f'{loc}: invalid event')
        if k == 'message':
            require(identifier(v.get('messageId')), f'{loc}: missing reply ID')
            r['replyId'] = v['messageId']
        else:
            require(k in ('task', 'statusUpdate') and isinstance(v.get('status'), dict),
                    f'{loc}: expected task or statusUpdate')
            r.update(taskId=v.get('id' if k == 'task' else 'taskId'),
                     state=v['status'].get('state'), contextId=v.get('contextId', ''))
    if 'kind' not in r and ('taskId' in r or 'replyId' in r):
        r['kind'] = 'receipt'
    kind, scope, msg, attempt, task, state, context, reply = (r.get(k, '') for k in FIELDS)
    require(identifier(scope) and identifier(msg), f'{loc}: supply scope and original messageId')
    require(kind in ('send', 'unknown', 'receipt'), f'{loc}: use send, unknown or receipt')
    require(identifier(attempt) or (kind == 'receipt' and attempt == ''), f'{loc}: missing attemptId')
    if kind != 'receipt':
        require(all(v == '' for v in (task, state, context, reply)), f'{loc}: unexpected receipt data')
    elif reply != '':
        require(identifier(reply) and task == context == '' and state in ('', 'REPLIED'),
                f'{loc}: ambiguous direct reply')
        state = 'REPLIED'
    else:
        require(identifier(task) and (context == '' or identifier(context)) and isinstance(state, str),
                f'{loc}: check taskId, contextId and state')
        state = state.removeprefix('TASK_STATE_')
        require(state in STATES - {'REPLIED'}, f'{loc}: unknown task state')
    operation, effect = r.get('operationId', ''), r.get('effectId', '')
    require(operation == '' or identifier(operation), f'{loc}: invalid operationId')
    require(effect == '' or (kind == 'receipt' and identifier(effect)), f'{loc}: invalid effectId')
    return (kind, (scope, msg), attempt, (scope, task, reply), state, context,
            operation, effect, 'operationId' in r or 'effectId' in r)


def records(buffers):
    size = count = 0
    require(1 <= len(buffers) <= 8, 'choose 1 to 8 files')
    for file_no, buf in enumerate(buffers, 1):
        size += len(buf)
        require(size <= LIMIT, '8 MiB combined limit')
        text = buf.decode('utf-8-sig')
        rows = text.replace('\r\n', '\n').split('\n')
        if rows[-1] == '':
            rows.pop()
        require(rows and rows[0].strip(), f'file {file_no}: empty input')
        header = None
        if not rows[0].lstrip().startswith('{'):
            header = next(csv.reader([rows.pop(0)], strict=True))
            require(len(set(header)) == len(header) and 'scope' in header and rows,
                    f'file {file_no}: check CSV header and data')
        for i, line in enumerate(rows, 2 if header else 1):
            count += 1
            require(count <= 50000, '50,000 row limit')
            loc = f'{file_no}:{i}'
            try:
                if header:
                    fields = next(csv.reader([line], strict=True))
                    require(len(fields) == len(header), 'column count')
                    raw = dict(zip(header, fields))
                else:
                    raw = json.loads(line, object_pairs_hook=unique,
                                     parse_constant=lambda _: require(False, 'number'))
            except (ValueError, csv.Error, RecursionError):
                raise ValueError(f'{loc}: invalid row or duplicate key') from None
            yield loc, normalize(raw, loc)


def reconcile(buffers, *, require_operations=False):
    business = []
    attempts, results, messages = {}, {}, {}
    observations = repeated = missing_links = 0
    issues = []

    def flag(reason, lines):
        issues.append(dict(reason=reason, lines=lines))

    for loc, (kind, key, aid, target, state, context, operation, effect, declared) in records(buffers):
        business.append((kind, (*key, aid), target, loc, operation, effect, declared))
        if not aid:
            missing_links += 1
            flag('missing_attempt_id', [loc])
            continue
        entry = attempts.setdefault((key, aid), {'send': [], 'unknown': [], 'receipt': []})
        entry[kind].append(loc)
        if kind != 'receipt':
            continue
        observations += 1
        result = results.setdefault(target, {'states': {}, 'contexts': {}})
        if context:
            result['contexts'].setdefault(context, loc)
        if state in TERMINAL:
            result['states'].setdefault(state, loc)
        messages.setdefault(key, {}).setdefault(target, loc)
        links = entry.setdefault('links', {})
        seen = links.setdefault(target, {})
        if state in seen:
            repeated += 1
        seen.setdefault(state, loc)

    sends = unresolved = matched = 0
    for entry in attempts.values():
        sent = entry['send']
        if not sent:
            flag('missing_send', entry['receipt'] + entry['unknown'])
            continue
        sends += 1
        if len(sent) > 1:
            flag('duplicate_send_id', sent)
        links = entry.get('links', {})
        if not links:
            flag('missing_receipt', sent + entry['unknown'])
            unresolved += 1
        elif len(links) > 1:
            flag('conflicting_receipts', sent + entry['receipt'])
            unresolved += 1
        else:
            states = next(iter(links.values())).keys() & TERMINAL
            if len(states) != 1:
                flag('conflicting_states' if states else 'pending', sent + entry['receipt'])
                unresolved += 1
            else:
                matched += 1
                if not states & {'REPLIED', 'COMPLETED'}:
                    flag('unsuccessful', sent + entry['receipt'])
    for targets in messages.values():
        if len(targets) > 1:
            flag('multiple_results', list(targets.values()))
    for result in results.values():
        for group, reason in [('contexts', 'context_conflict'), ('states', 'terminal_conflict')]:
            if len(result[group]) > 1:
                flag(reason, list(result[group].values()))
    summary = audit(business, flag, require_operations)
    return dict(schema='a2a-receipts-v1', result='review' if issues else 'ok',
                attempts=sends, matched=matched, unresolved=unresolved,
                observations=observations + missing_links, unlinked=missing_links,
                distinct_results=len(results), repeated_observations=repeated,
                retry_authorized=False, issues=issues, **({'operations': summary} if summary else {}))
