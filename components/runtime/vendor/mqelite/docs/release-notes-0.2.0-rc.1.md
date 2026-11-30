# MQElite 0.2.0 RC1

This release candidate adds the production staging layer without activating a
production service.

- Adds `mqelite-run-all`, a strict manifest-driven multi-persona runner.
- Runs one sequential daily `reconcile → index` pipeline under a nonblocking
  global lock and isolates per-persona failures.
- Keeps scheduler output content-free and bounds each subprocess to 30 minutes.
- Adds a first-install, copy-based permanent-root bootstrap with verified
  artifacts, versioned runtime, private config/key state, and atomic placement.
- Generates a resolved LaunchAgent and an official Codex stdio MCP config table,
  both disabled and uninstalled.
- Keeps monthly archive generation/commit outside the automatic daily job.
- Reports the installed package version in MCP initialization and packages both
  console entrypoints in the reproducible wheel.

The intended first live target is `test-beta`. Formal personas, scheduler load,
MCP configuration edits, and legacy import remain separately authorized gates.
