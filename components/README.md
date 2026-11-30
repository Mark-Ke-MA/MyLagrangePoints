# Components

Sanitised snapshot of the code that actually runs the system, exported with
[`tools/export_snapshot.py`](../tools/export_snapshot.py) and checked with
[`tools/check_public.py`](../tools/check_public.py). Private names, paths,
hosts, thread IDs and internal commit hashes are replaced; deployment scripts,
credentials, run records and private data are left out. Design rationale lives
in [`docs/`](../docs/); this directory is the "how".

| Path | What it is | Language |
| --- | --- | --- |
| [`runtime/`](runtime/) | One agent's runtime package, kept in its real layout (see below) | Python |
| [`runtime/src/lagrange_runtime/`](runtime/src/lagrange_runtime/) | GUI-hosted runtime, keepalive, main-session lifecycle, maintenance coordinator, backup and checkpoints, permission compiler | Python |
| [`runtime/vendor/router/`](runtime/vendor/router/) | Router: platform ingress, durable job state machine, outbox, main-session binding and generation history, release tooling | Go |
| [`runtime/vendor/mqelite/`](runtime/vendor/mqelite/) | MQElite: verbatim daily memory, cold archives, FTS5 index, Recall MCP tools | Python |
| [`runtime/vendor/cleanup/`](runtime/vendor/cleanup/) | Session retention: reference graph, protection rules, ordered deletion and recovery | Python |
| [`observatory/`](observatory/) | Read-only observatory: collector, local web server, dashboard with a synthetic demo mode | Python, JS |
| [`persona-assembly/`](persona-assembly/) | Assembles each agent's instructions from a personal source plus a shared team source; preview, check, deploy, restore | Python |

**Why `vendor/`?** Each agent's runtime is released as one immutable package
with the Router, MQElite and cleanup built in, and the runtime code imports
them by these paths. They are self-built components, not third-party code.
Splitting them apart would mean changing code that has been in production.
The six agents run their own copies of this package, built from the same code;
the snapshot shows one of them.

## Running the tests

Python 3.11+ and Go 1.26. No third-party Python packages are needed.

```bash
# Go (fetches gorilla/websocket and the Feishu SDK declared in go.mod)
cd runtime/vendor/router && go test ./...

# Python suites (run each from its own directory)
cd runtime && PYTHONPATH=src python3 -m unittest discover -s tests
cd runtime/vendor/mqelite && PYTHONPATH=src:. python3 -c 'import sys,unittest; sys.argv=["t"]; unittest.main(module=None, argv=["t","discover","-s","tests"])'
cd runtime/vendor/cleanup && python3 -m unittest discover -s tests
cd observatory && python3 -m unittest discover -s tests && for t in tests/*.mjs; do node "$t"; done
```

Original laptop run before the rescue fixture was corrected (Python 3.12, 2026-11-30):

| Suite | Result |
| --- | --- |
| Router (Go) | 28 packages pass |
| MQElite | 177 / 177 |
| Observatory | 19 / 19, plus 3 Node checks |
| Runtime | 316 / 321 |
| Cleanup | 66 / 67 |

Four Runtime rescue tests failed because the exported owner path did not match
the test runner's home. The corrected fixture uses the runner's home for the
owner check. All four passed without a mounted backup volume. The other
two cases (one Runtime, one Cleanup) require Python 3.14's `compression` module
and are expected to fail on the laptop's Python 3.12. On the host with Python
3.14, the corrected snapshot passed all 324 Runtime and 85 Cleanup tests.

## Trying the observatory

```bash
cd observatory && python3 server.py --port 8768 --snapshot /nonexistent
```

Open <http://127.0.0.1:8768/> and switch **数据** to **演示布局**. Every status,
anomaly and curve in that view is synthetic. Without a real snapshot, the default
view correctly reports that no data is available.
