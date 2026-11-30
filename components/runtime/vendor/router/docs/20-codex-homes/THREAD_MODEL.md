# Thread and protected main model

## Thread semantics

A thread is a logical persistent conversation identified by `thread_id`.
On disk it may appear in a dated rollout JSONL path and shared indexes, but it
is not defined by a dedicated directory.

Starting a new thread gives a clean immediate context. It still belongs to the
same persona runtime and can receive the same protected persona injection.
This is the Codex equivalent of preserving persona continuity while periodically
cleaning session context.

## Protected main alias

Target registry example:

```text
system/main -> <actual_thread_id>
```

`main` is an architectural role assigned to an ordinary Codex thread:

- default entry for the persona;
- long-running primary timeline;
- protected against deletion, archival, implicit replacement, or fork rebinding.

Normal conversation appends to main. “Do not modify main” means do not change
the alias, delete/archive the target, or replace it without owner authorization.

## Clean-main rotation

```text
old main creates handoff
  -> create clean successor
  -> inject protected persona source and handoff
  -> validate successor
  -> atomically switch main alias
  -> archive old main read-only
```

Only an owner-authorized rotation may update the alias.

## Fork

Forking `M` creates `F` with context up to the fork point. Afterwards they
diverge. A fork never changes `persona/main` and never silently changes frontend
routing. Information returns through an explicit handoff.

## Independent work tasks

Telegram and Feishu remain permanently bound to the protected `main`. They do
not expose Router-managed sidetracks, thread selection or switching.

When formal work needs an independent task, the owner is assumed to have
Laptop access and uses Codex GUI's native new-task, fork and task-management
capabilities. Those tasks remain native Codex tasks and never silently rebind
the bridge endpoints or protected `main`.

No standardized main-inbox protocol is currently required. A side task can
summarize or hand off its result through ordinary natural-language
instructions. Semantic thread search is likewise deferred unless real task
volume creates a demonstrated retrieval problem. These are deliberate scope
choices, not production-readiness gaps.
