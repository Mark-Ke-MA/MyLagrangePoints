# MQElite 0.1.0-rc.2

RC2 closes the current-main-only gap in RC1. It consumes the proposed Router
2.0 canonical main epoch history, validates the full requested day before any
turn read, and builds one deterministic L2 across initialization, rotation,
rollback, and re-rotation epochs.

The adapter uses integer UTC nanoseconds for epoch boundaries and preserves
Codex persisted milliseconds. Legacy migration baselines are supported without
inventing pre-migration rotation times. Config schema v2 replaces the old main
descriptor path with an explicit persona-bound history socket.

All development evidence is synthetic. Router 1.x does not implement the live
socket, so production activation remains blocked on Router 2.0 and the joint
acceptance checklist. No production runtime, real history, scheduler, MCP
registration, or external release was changed.
