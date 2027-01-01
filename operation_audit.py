"""A caller key groups sends. Only externally verified posting IDs count as effects."""


def audit(rows, flag, required=False):
    if not required and not any(r[4] or r[5] or r[6] for r in rows):
        return None

    bindings, messages, groups, owners = {}, {}, {}, {}
    mapped = missing = 0
    for kind, key, target, loc, operation, effect, declared in rows:
        if kind != 'send':
            continue
        if not operation:
            flag('missing_operation', [loc])
            missing += 1
            continue
        mapped += 1
        scope, msg, _ = key
        group = (scope, operation)
        groups.setdefault(group, {'results': {}, 'effects': {}})
        messages.setdefault((scope, msg), {}).setdefault(group, loc)
        bindings.setdefault(key, {}).setdefault(group, loc)

    for values in messages.values():
        if len(values) > 1:
            flag('operation_conflict', list(values.values()))

    for kind, key, target, loc, operation, effect, declared in rows:
        if kind == 'send':
            continue
        binding = bindings.get(key, {})
        if len(binding) != 1:
            continue  # orphan or conflicting IDs already flagged
        group, start = next(iter(binding.items()))
        if operation and group[1] != operation:
            flag('operation_conflict', [start, loc])
            continue
        if kind == 'receipt':
            groups[group]['results'].setdefault(target, loc)
            if effect:
                groups[group]['effects'].setdefault(effect, loc)
                owners.setdefault((group[0], effect), {}).setdefault(group, loc)

    splits = multiple = with_effect = 0
    for evidence in groups.values():
        results, effects = evidence['results'], evidence['effects']
        if len(results) > 1:
            flag('operation_multiple_results', list(results.values()))
            splits += 1
        if effects:
            with_effect += 1
        if len(effects) > 1:
            flag('operation_multiple_effects', list(effects.values()))
            multiple += 1
    for values in owners.values():
        if len(values) > 1:
            flag('effect_reused', list(values.values()))
    return dict(requests=len(groups), mapped_sends=mapped, unmapped_sends=missing,
                with_multiple_results=splits, with_effect_ids=with_effect,
                with_multiple_effects=multiple)
