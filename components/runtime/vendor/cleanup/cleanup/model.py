from dataclasses import dataclass, field


@dataclass(frozen=True)
class Thread:
    id: str
    archived: bool
    archive_marker: str
    parent: str | None = None
    references: tuple[str, ...] = ()
    internal: bool = False
    idle: bool = True
    paths: tuple[str, ...] = ()
    created_at: float | None = None


@dataclass
class Plan:
    order: list[str] = field(default_factory=list)
    reasons: dict[str, list[str]] = field(default_factory=dict)
    dependencies: dict[str, set[str]] = field(default_factory=dict)
    groups: dict[str, set[str]] = field(default_factory=dict)


def observe_archives(threads, previous, now):
    """Persisted first-observation timer; activity or archive moves reset it."""
    current = {}
    for t in threads.values():
        if t.internal or not t.archived:
            continue
        old = previous.get(t.id, {})
        first = old.get('first_seen', now)
        if old.get('marker') != t.archive_marker or not isinstance(first, (int, float)) or first > now:
            first = now
        current[t.id] = dict(marker=t.archive_marker, first_seen=first)
    return current


def build_plan(threads, archive_state, now, protected, retention_seconds=259200):
    plan = Plan()
    owners = {}
    def owner(tid, trail=()):
        if tid in owners:
            return owners[tid]
        if tid in trail or tid not in threads:
            raise ValueError('broken spawned ancestry')
        t = threads[tid]
        if t.internal:
            if not t.parent:
                raise ValueError('internal thread missing parent')
            # Keep an orphan subtree visible and protected instead of aborting
            # every unrelated group. Only explicit pending recovery may remove it.
            result = owner(t.parent, (*trail, tid)) if t.parent in threads else tid
        else:
            result = tid
        owners[tid] = result
        return result
    for tid in threads:
        root = owner(tid)
        plan.groups.setdefault(root, set()).add(tid)
    for root, members in plan.groups.items():
        t = threads[root]
        reasons = []
        if t.internal:
            reasons.append('orphaned_internal')
        if not t.archived:
            reasons.append('not_archived')
        stamp = archive_state.get(root, {})
        if stamp.get('marker') != t.archive_marker or now - stamp.get('first_seen', now) < retention_seconds:
            reasons.append('archive_grace')
        for member in members:
            reasons.extend(protected.get(member, []))
        if any(not threads[m].idle for m in members):
            reasons.append('group_active_or_unknown')
        plan.reasons[root] = sorted(set(reasons))
        plan.dependencies[root] = set()
    # If any member of group X references group Y, delete X before Y.
    for tid, t in threads.items():
        for ref in t.references:
            if ref in owners and owners[ref] != owners[tid]:
                plan.dependencies[owners[tid]].add(owners[ref])
    # Non-candidates protect their entire referenced ancestry.
    queue = [r for r in plan.groups if plan.reasons[r]]
    while queue:
        root = queue.pop()
        for dep in sorted(plan.dependencies[root]):
            if not plan.reasons[dep]:
                plan.reasons[dep].append('retained_reference')
                queue.append(dep)
    candidates = {r for r in plan.groups if not plan.reasons[r]}
    incoming = {r: 0 for r in candidates}
    for root in candidates:
        for dep in plan.dependencies[root] & candidates:
            incoming[dep] += 1
    ready = sorted(r for r, count in incoming.items() if count == 0)
    while ready:
        root = ready.pop(0)
        plan.order.append(root)
        for dep in sorted(plan.dependencies[root] & candidates):
            incoming[dep] -= 1
            if incoming[dep] == 0:
                ready.append(dep)
                ready.sort()
    for root in candidates - set(plan.order):
        plan.reasons[root].append('reference_cycle_or_blocked_ancestor')
    return plan


def execute_plan(plan, delete, recheck):
    """Recheck before each group; failed referrers block ancestors, not peers."""
    result = {}
    blocked = set()
    def block_ancestors(root):
        for dep in plan.dependencies.get(root, ()):
            if dep not in blocked:
                blocked.add(dep)
                block_ancestors(dep)
    for root in plan.order:
        if root in blocked:
            result[root] = 'blocked_by_failed_reference'
            continue
        try:
            if not recheck(root):
                result[root] = 'changed_since_plan'
                block_ancestors(root)
                continue
        except Exception as exc:
            result[root] = 'recheck_failed:' + type(exc).__name__
            block_ancestors(root)
            continue
        try:
            delete(root)
            result[root] = 'deleted'
        except Exception as exc:
            # A timeout is not success. No automatic retry, even on the next run
            # until the durable pending record has been reconciled.
            result[root] = 'delete_failed:' + type(exc).__name__
            block_ancestors(root)
    return result
