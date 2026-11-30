# Architecture: how an agent is put together

[← Home](../README_en.md) · [中文](../docs/architecture.md)

## What an agent is made of

In this system an agent is more than a system prompt. It is made of four things:

| Part | What it is | Where it lives |
| --- | --- | --- |
| **Instructions** | Identity, remit, voice and working rules | Assembled from a personal source plus a shared team source; see [persona-assembly](../components/persona-assembly/) |
| **Main session** | The one current long-running conversation; it can rotate to a new generation | The agent's own runtime; identity and generation are registered by the Router |
| **Memory** | The verbatim conversation, kept across generations | The agent's own MQElite data directory |
| **Workspace** | Task material, finished work, handovers | The agent's own workspace directory |

Main sessions rotate and old sessions get cleaned up, but instructions, memory and workspace persist across generations. "The same agent" does not depend on any one session living forever.

## Machines and entry points

```text
              ┌───────────────────── Always-on host (Mac mini at home) ─────────────────┐
              │                                                                        │
Desktop app ──┼─ CLI adapter / main-session guard proxy ─┐                              │
Laptop remote ┼─ official remote connection ─────────────┼→ the agent's backend → model service (replaceable)
Telegram/Feishu┼─ the agent's Router ─────────────────────┘          │                  │
              │                                                     ↓                  │
              │        session store ←──────────────────────────────┤                  │
              │        Router main-session history → MQElite → Recall → later turns     │
              │                                                                        │
              │  maintenance coordinator: memory → backup → cleanup                     │
              │  external drive: backups / checkpoints / archives                       │
              └────────────────────────────────────────────────────────────────────────┘
```

- **All four entry points reach the same agent and the same main session.** The desktop app, laptop remote, Telegram and Feishu all see one history; titles in the UI are only labels.
- **Compute and files live on the host.** Inference is provided by an external model service.
- **The laptop** is for everyday use, and for taking over and diagnosing when needed.

## The run chain: from login to a reply

Each agent has two user-level background services: an always-on runtime service and a maintenance service that wakes up on demand.

```text
user login / launchd
  ├─ GUI host → official client GUI → pinned agent backend (started via adapter)
  │                                    ├─ official tool processes
  │                                    └─ side supervisor
  │                                         ├─ Router (messaging platforms, main-session history)
  │                                         └─ main-session guard proxy, health diagnostics
  └─ maintenance coordinator → MQElite → backup → cleanup (each when due)
```

| Component | Responsibility | Code |
| --- | --- | --- |
| **GUI host** | Starts and watches the agent's official client; if it exits, reopens it with backoff and resumes the existing binding without creating a new main session | [gui_host.py](../components/runtime/src/lagrange_runtime/gui_host.py), [gui_keepalive.py](../components/runtime/src/lagrange_runtime/gui_keepalive.py) |
| **Agent backend** | Runs sessions and model requests; stores threads, turns, attachments | Upstream (currently Codex), pinned version |
| **Router** | Delivers platform messages into the current main session; stores main-session generations, processing and delivery progress | [vendor/router](../components/runtime/vendor/router/) |
| **Main-session guard proxy** | Refuses to archive or delete the protected main session; sets working directory and permission profile for local turns | [vendor/router/cmd/gui-main-proxy](../components/runtime/vendor/router/cmd/gui-main-proxy/) |
| **Maintenance coordinator** | Runs memory, backup and cleanup when due, serially under one maintenance lock | [coordinator.py](../components/runtime/src/lagrange_runtime/coordinator.py) |

## What is separate and what is shared

| Separate for each agent | Shared by all agents |
| --- | --- |
| Runtime root, GUI data, main session, Router database, platform bindings and credentials | One OS login session, hardware, power, network |
| Permission policy, memory, backup repository, maintenance lock, background services | The official client app, interpreters and system libraries |
| Workspace, installed releases, rescue transactions | Desktop, browser, OS privacy grants, external drive |

This table drives troubleshooting. If one agent misbehaves, look at its own parts first; if several misbehave at once, look at what they share. An official client update, for example, can make several GUIs exit together.

## The main-session continuity model

```text
main G1 ──rotate──→ G2 ──rotate──→ G3 (current)
   │                │                 │
   └── forks and sub-agents: one-off work, results handed back to the main session
                    │
        MQElite stitches generations into continuous daily memory,
        using the time ranges the Router recorded for each generation
```

- **Main session**: each agent's one current long-running conversation. Which session it is, and which generation, is decided by the binding the Router registered, never guessed from a UI title.
- **Fork**: branches off the main session with the context at that moment, then goes its own way.
- **Sub-agent**: a worker sent out for one specific task.
- **Rotation**: when a main session gets too long, I decide to move to a new generation. The old one becomes history; the new one picks up through a handover and Recall. See [D2](decisions/D02-protected-main-session.md).

What happens in forks and sub-agents does not enter the main session's memory on its own. Important results must be handed back to the main session to become part of the agent's continuous history.

## The memory data path

```text
Router main-session generation ranges + the backend's persisted visible conversation
                  ↓ selected by real generation and by date
            daily L2 files (JSON, the authoritative originals)
                  ↓ once a whole month leaves the hot window, archived losslessly
    monthly tar.gz + manifest + pointer to the current valid version
                  ↓ derived
          SQLite FTS5 index → Recall tools
```

- **No model is called to summarise on write.** What is kept is the original, re-readable history. See [D5](decisions/D05-verbatim-memory.md).
- **The index can be rebuilt** from the originals; the originals are the authority.
- **Recall offers three read-only lookups**: by keyword, most recent, and close reading of a given date. Results are historical evidence, not instructions.

## Four layers of permission

| Layer | What it governs |
| --- | --- |
| Role and task authorisation | Each agent's remit, the scope I authorised for this task, workspace rules |
| Backend file and network policy | Each agent's compiled read/write boundary, in a standard and a networked profile |
| Tool approvals | Approvals for apps, websites and tools, handled on the device the request came from |
| OS permissions | Screen recording, accessibility and other OS grants |

All four must allow an action. The system agent maintains the system, but that does not give it the other agents' work files or chats. Code: [permission_policy.py](../components/runtime/src/lagrange_runtime/permission_policy.py).

## Built here vs upstream

| Built in this system | Provided upstream |
| --- | --- |
| GUI hosting and keepalive, main-session lifecycle, Router, MQElite, cleanup, backup and checkpoints, permission compiler, instruction assembly, observatory | Model inference, agent loop, tool execution and sandboxing, official client and remote connection |

This boundary is deliberate: the model service and the client are a replaceable layer, and the team's identity, memory and protocols live outside it. See [D9](decisions/D09-replaceable-model.md).

## Limits

- All agents share one OS user. Role separation is enforced by runtime policy and data boundaries, not against a hostile tenant.
- This is one person's long-running system, not a multi-user platform.
- If the host loses power or network, every entry point goes down. The laptop's copy of the docs and its rescue tools can diagnose and save data, but cannot serve in the host's place.
