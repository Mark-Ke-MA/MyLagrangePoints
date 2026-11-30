# Collaboration: how the AI and I build this together

[← Home](../README_en.md) · [中文](../docs/collaboration.md)

In one line: **I own the architecture, the specifications and the acceptance testing; most of the implementation is done by AI coding agents.**

That can be read as "I have the ideas and the AI does the work". The real collaboration is finer-grained. This page sets out who does what, how work is accepted, and which decisions were mine.

## Who is involved

| Role | Responsible for |
| --- | --- |
| **Me (owner)** | Spotting needs; setting specifications and constraints; making key trade-offs; deciding when to rotate and when to migrate; acceptance; the deploy and recovery steps only the owner can run |
| **System agent** (resident) | Diagnosis, code changes, builds, system documentation, keeping evidence |
| **Other role agents** | Day-to-day work in their own areas, coordinating through handover mailboxes |
| **Test agent** | The first real test of any change to the underlying system, using synthetic material only |
| **External advisor agent** | A second opinion and rescue diagnosis; read-only on the production system |

## How work flows

1. **Specification and acceptance criteria first**: what problem is being solved, what counts as done, which scenarios must be covered.
2. **Agents implement**: source analysis, patches, tests and operational tools.
3. **Acceptance against the checklist**: I run the scenarios on Test or through the real entry points and check the results.
4. **Evidence**: conclusions, receipts and acceptance data go into Records so they can be traced later.

## Decisions that are verifiably mine

Each of these is backed by the conversation record or an acceptance receipt from the time:

| Decision | What it was |
| --- | --- |
| Team composition | Proposing, naming, launching and retiring every role |
| Lightweight memory | 07-27: proposed dropping the old memory system for verbatim storage plus light search, and drove it through |
| Moving to Codex | 07-27: proposed the move on condition that messaging stayed reachable around the clock; 07-30: chose to move the system agent first |
| A permanent test instance | 08-01: proposed it, named it, approved it |
| Timeout limits | 08-14: set the limits to 180 / 180 / 300 seconds and approved release v2.3.1 |
| Test first | Permission fixes (08-05) and the GUI-hosting migration (October) were both tried on Test before rolling out in batches |
| When to rotate | I decide when a main session rotates, and proposed rotation as the remedy for long sessions |
| Two copies before retiring | 08-04: required a recoverable double copy before the old stack was retired |
| Observatory | Asked for five conversation curves on one axis and specified colours, ordering, sampling and layout |
| Permission boundaries | 03-17: set each agent's workspace boundary and the rules for handling outside input |

## Driven by my constraints, designed and built by agents

Router and MQElite contain some careful mechanisms: recording intent before submitting, an outbox, input de-duplication, lease scheduling, a recoverable ledger, bounded retrieval. There is no longer a record of who first proposed each of them, so I do not claim them as my designs.

What I can say is that **the constraints they satisfy were mine**:
- reachable from every entry point around the clock;
- messages accepted only from known sources;
- a platform resend must never run a task twice;
- a failed delivery must never rerun the task;
- memory must be verifiable and reproducible.

## A concrete example: acceptance on 08-03

Once an agent had traced the problem to timestamp handling, the plan was a small patch. I did not stop there. I turned it into a lifecycle workstream and added the scenarios that had to be covered: in-flight turns, interruption, inserted input, abnormal backend exit. Then I ran each one on Test and confirmed the missing tail could be recalled. See the [post-mortem](incidents/2026-08-03-truncated-memory.md).
