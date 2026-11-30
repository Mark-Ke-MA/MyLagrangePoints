# D3 · From a shared backend to one GUI-hosted runtime per agent

[← Design decisions](README.md) · [中文](../../docs/decisions/D03-gui-hosted-runtime.md)

## Context

When we moved to Codex in July, the need was "close the laptop and still reach them from my phone". So all agents shared one always-on command-line backend.

By October the need had changed: I wanted the agents to use the **official client's native capabilities**, such as the browser and computer use. Those depend on an authorisation link between the official GUI and its own backend, which a shared backend cannot provide.

## Options considered

1. **Keep the shared backend** and find another way to reach the native capabilities.
2. **Share one GUI**, with all agents inside one client.
3. **One GUI-hosted instance per agent**, each with its own pinned backend, Router and maintenance chain.

## Decision

Option 3, rolled out in this order:

1. **10-25**: the system agent moved from the laptop to the host first and was accepted on local use, remote use, both messaging platforms, restart and recovery.
2. **10-26 to 10-30**: the other agents moved one at a time. I insisted on **trying Test first, then rolling out in batches**.
3. **10-29**: once all six instances were independent, the shared backend was retired, keeping every existing main session.
4. **11-05**: the computer-use tool requires the connecting process and two levels of its parents to carry official signatures, so the launch chain was adjusted. After its checks, the adapter now hands control to the official CLI directly (exec), and the self-built services are managed by a side supervisor.

## Consequences

- **Benefits:**
  - native capabilities work;
  - one agent's backend failing does not affect the others;
  - if the GUI exits, the outer host reopens it with backoff and resumes the existing binding, without creating a new main session.
- **Costs:**
  - the official client is now part of the run chain, so the client exiting interrupts that agent's backend;
  - all six instances share one client app, and one official update can make several GUIs exit at once, hence a compatibility check after every official GUI update;
  - upkeep is six-fold; each agent gets its own release built from the same code.

## Verification

- Each instance was accepted individually during migration on local use, remote use, both messaging platforms, restart and recovery.
- The runtime has 321 tests; those covering GUI hosting, keepalive and transport are in `tests/test_gui_*.py`.

## Code

- [gui_host.py](../../components/runtime/src/lagrange_runtime/gui_host.py), [gui_keepalive.py](../../components/runtime/src/lagrange_runtime/gui_keepalive.py), [gui_sidecar.py](../../components/runtime/src/lagrange_runtime/gui_sidecar.py)
- [runtime.py](../../components/runtime/src/lagrange_runtime/runtime.py)
- [GUI_OWNED.md](../../components/runtime/GUI_OWNED.md)

## Limits

These are per-user background services, not system daemons. After a logout or power loss, the login session has to be restored first.
