# MyLagrangePoints · A long-running multi-agent system built by a research scientist

[中文](README.md) | English

I am an astrophysics PhD student. Since March 2026 I have handed my day-to-day work to a team of always-on AI agents. There is one each for running the system, my job search, research writing, research code, and everyday life, plus a permanent test agent. They run on a Mac mini at home, and I work with them through the local desktop app, remotely from my laptop, and over Telegram and Feishu.

The hard part was never getting an AI to answer a question. It was keeping the agents working **over the long run**:
- keeping a conversation continuous across months;
- keeping memory verifiable and retrievable;
- diagnosing failures and recovering from them;
- keeping the system itself observable and maintainable;
- carrying the whole team across when the model or platform changes.

This repository records how I turned needs into specifications, the trade-offs I made, the incidents I went through, and the mechanisms that came out of them.

> **My role:** I own the architecture, the specifications and the acceptance testing. Most of the implementation was done by AI coding agents. See [Collaboration](docs_en/collaboration.md) for the details.

| Running | Team | Entry points | Last 30 days | Main-session rotations | Own code | Tests |
| --- | --- | --- | --- | --- | --- | --- |
| **259 days** | **5 + 1** agents | **4** | **1,208** messages, ~40 a day | **13** | 17k lines Python · 12.5k lines Go | ~**900** |

<sub>As of 2026-11-30. Messages counts only my messages in the five main agents' main sessions. Line counts exclude tests and third-party code.</sub>

## Architecture at a glance

```mermaid
flowchart LR
    U[Me] --> G[Desktop app on the host]
    U --> R[Remote from laptop]
    U --> M[Telegram / Feishu]
    M --> RT["Router<br/>message routing · main-session binding"]
    G --> B
    R --> B
    RT --> B["One GUI-hosted runtime<br/>per agent"]
    B --> LLM[Model service]
    B --> W[Each agent's workspace]
    RT -->|main-session generation history| MQ["MQElite<br/>verbatim memory archive"]
    B -->|persisted conversations| MQ
    MQ -->|Recall| B
    MT["Maintenance chain<br/>memory → backup → cleanup"] -.-> B
    OB["Read-only observatory"] -.->|counts only| B
```

Each of the six agents has its own runtime, main session, memory, permissions and workspace. All six share one host and one official client app. See [Architecture](docs_en/architecture.md).

## The team grew out of use

The number of agents was never designed up front. It started in March with three: system, job search and research. Every agent added, reshaped or retired since then answered a specific need. Two roles I tried in March, design and entertainment, were retired; the research role was rebuilt from scratch in April.

| Agent | Joined | Why it exists |
| --- | --- | --- |
| **System** | 03-17 | Coordinates the team and proposes system-wide changes; I make the actual changes |
| **Pathway** | 03-17 | Reads my CV, screens jobs and plans my career, which takes understanding both my research and my code |
| **Coding** | 03-21 | Develops and maintains my research code (data processing and analysis), so it has to understand the science behind it |
| **Research** | 04-29 | Runs a rebuilt paper workflow: reads material prepared on a schedule, discusses it with me, builds up paper and concept cards |
| **Test** | 08-01 | Every change to the underlying system is first tried on a real instance that only ever sees synthetic data |
| **Life** | 09-08 | Split off from Pathway once the job search got busy |

The rule behind the split: in the space of my needs, each dense "cluster" gets its own agent, and when one agent's combined load gets too high, it divides. See [D1](docs_en/decisions/D01-split-by-responsibility.md) and the [story](docs_en/story.md).

## Nine design decisions

| # | Decision | In one line |
| --- | --- | --- |
| [D1](docs_en/decisions/D01-split-by-responsibility.md) | Split agents by clusters in the space of needs | Too fine raises coordination and upkeep cost; too coarse raises cognitive load and token cost |
| [D2](docs_en/decisions/D02-protected-main-session.md) | One protected main session per agent | Long-term continuity lives in the main session; one-off work goes to forks and sub-agents |
| [D3](docs_en/decisions/D03-gui-hosted-runtime.md) | Move from a shared backend to GUI-hosted runtimes | Each agent runs on its own and gets the official client's native capabilities |
| [D4](docs_en/decisions/D04-intent-before-submit.md) | Record intent before submitting; separate execution from delivery | A platform resend never runs a task twice; a failed delivery never reruns the task |
| [D5](docs_en/decisions/D05-verbatim-memory.md) | Archive memory verbatim, no summaries | Verifiable and reproducible; a broken index is rebuilt from the originals |
| [D6](docs_en/decisions/D06-guarded-cleanup.md) | Cleanup must pass three gates | Grace period, reference graph, memory coverage: better to delete too little than the wrong thing |
| [D7](docs_en/decisions/D07-out-of-band-rescue.md) | Out-of-band rescue and quiesced checkpoints | The rescue tool must not break along with the system it rescues |
| [D8](docs_en/decisions/D08-read-only-observatory.md) | Read-only observation; missing is not zero | Visible, but never touching content or inventing data |
| [D9](docs_en/decisions/D09-replaceable-model.md) | A replaceable model and platform | Identity, memory and protocols are my plain files; three model providers and two platform moves so far |

## Three incidents

| Date | Incident | What it left behind |
| --- | --- | --- |
| [2026-08-03](docs_en/incidents/2026-08-03-truncated-memory.md) | Three days after migration, a day's memory file was cut short | A one-line patch grew into lifecycle acceptance testing |
| [2026-08-14](docs_en/incidents/2026-08-14-cold-resume-timeout.md) | A long session's cold resume exceeded a fixed timeout, so a valid recovery was rejected | New timeout limits, backfilled memory, the first cross-rotation acceptance |
| [2026-10-23](docs_en/incidents/2026-10-23-rotation-failure.md) | The first routine main-session rotation failed and the system agent went dark | Pre-flight checks, "before commit, resume the old; after commit, resume the new", out-of-band rescue |

## Where to start

| If you want | Go to |
| --- | --- |
| A 9-page portfolio PDF (Chinese) | [portfolio/MyLagrangePoints.pdf](portfolio/MyLagrangePoints.pdf) |
| The project in five minutes | This page → [Story](docs_en/story.md) → [10-23 post-mortem](docs_en/incidents/2026-10-23-rotation-failure.md) |
| How it is built | [Architecture](docs_en/architecture.md) → [Design decisions](docs_en/decisions/) |
| How it is maintained | [Operations](docs/operations.md) (Chinese) |
| How the team works together | [Workspace specimen](specimen/) (Chinese): the protocols in actual use, and [one task end to end](specimen/WALKTHROUGH.md) |
| How I split the work with AI | [Collaboration](docs_en/collaboration.md) |
| The code | [components/](components/): runtime, Router, memory, cleanup, observatory, instruction assembly |
| What the names mean | [Glossary](docs_en/glossary.md) |

## About this repository

- **This is a portfolio, not an installable product.** The code is a sanitised snapshot of the running system and its tests run locally. Deployment scripts, credentials and private data are not included. No licence to reuse is granted; see [NOTICE](NOTICE.md).
- **The model service is a replaceable layer.** Today it uses OpenAI's models and client (Codex); the model, the agent loop, tools and sandboxing come from upstream. What this repository shows is the long-running collaboration infrastructure built around them, which can move as a whole. See [D9](docs_en/decisions/D09-replaceable-model.md).
- **The name.** Lagrange points are the five places where a small body can co-orbit stably with two large ones. Each of the five main agents takes one.
