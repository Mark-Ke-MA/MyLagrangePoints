# Story: how the team grew, and how the system went through three generations

[← Home](../README_en.md) · [中文](../docs/story.md)

This system was not built from a blueprint. It started from a plain need, more help, and over 259 days of daily use the needs kept reshaping it. This page follows two threads in time: **how the team took shape**, and **how the system carrying it changed generations**.

## 1. The team grew out of use

### The start (2026-03-17)

The first three were system, job search and research.

- **System**: once several assistants are online, someone has to coordinate. That means reaching the other members, keeping their workspaces apart, handling outside input, and analysing system-wide settings and proposing changes. It proposes; I make the actual changes.
- **Pathway**: it started by reading my CV and screening jobs. I soon realised that judging what someone is suited for means understanding both their research and their code. So its long-term remit became "career planning", not just "applications".

### Specialising as it was used

| When | Change | The need behind it |
| --- | --- | --- |
| 03-21 | **Coding** joins | I needed someone to read, develop and maintain my research code, the data processing and analysis code. At first it only read code: explaining it to people who did not write it, feeding technical experience to Pathway, and turning my vague change requests into precise instructions a coding tool could execute. It gradually took over developing, debugging and maintaining that code. Analysis code only makes sense with the science behind it, so it also needs a working grasp of the physics. |
| March | Tried a design/arts role and an entertainment/culture role | I wanted to see whether more of my interests could go to agents. Both were later retired. |
| 04-29 | **Research** rebuilt | There had been a research role since March, but in April I rebuilt the paper workflow. Scheduled jobs prepare material; the research agent reads it and discusses it with me; the workspace builds up paper cards and concept cards. The old agent's history no longer fitted the new workflow, so I archived it and let the new one start with a fresh memory. |
| 08-01 | **Test** set up | During the platform migration I realised that every future change to the underlying system would need a real, connected instance that only experiments on synthetic data. So I made a permanent test instance. It has the fewest dependencies, and the main agents never have to be the first to try a change. |
| 09-08 | **Life** joins | Early on the job search was quiet, so Pathway also handled my everyday errands. Once the job search got busy, carrying the errands as well was too much cognitive load, so they split off to a new agent. |

**The point of this thread:** the number of agents was never designed in advance. My rule is that each dense "cluster" in the space of my needs gets an agent, and an agent whose combined load passes a limit divides. But I could not see that space beforehand, so the timeline above is really a **Monte Carlo survey** of it. Each new agent is a sample point. A wrong guess gets retired; a cluster that grows dense gets split. The full rule is in [D1](decisions/D01-split-by-responsibility.md).

## 2. Three generations of the system

### Generation 1: OpenClaw and a home-made memory (03-17 to July)

The first system ran on OpenClaw. Its model was first GLM via OpenRouter, then MiniMax from 03-20. So the agents could remember earlier work, it had a home-made local memory system, MemoquasarEterna, which went from v0.1 to v3.1 between March and April and ended up with three layers.

### Generation 2: moving to Codex (07-27 to 08-05)

On 07-27 I noticed two things:
- most of the continuity of long-term collaboration already lived in **workspace documents that could move with us**;
- the memory system was getting heavier, harder to maintain, and too tightly bound to the platform underneath.

So I proposed two changes. One was a lightweight memory: keep the conversation verbatim, with a light search on top (this became MQElite). The other was to move the base to Codex, on condition that messaging from my phone stayed reachable around the clock.

The migration went in this order:

1. **07-29**: the new architecture was accepted on a test instance.
2. **07-30**: I chose to move the system agent first. The old system agent wrote a handover and stood down.
3. **07-31**: the new Router and MQElite passed a joint acceptance test. One supplies the time range in which each generation of a main session was active; the other uses it to check memory order across rotations and across days. The main agents started connecting.
4. **08-03**: MQElite v1.1.0 went live, and met its [first incident](incidents/2026-08-03-truncated-memory.md) the same day.
5. **08-05**: the old stack was retired. At my request, a **recoverable double copy** was kept before anything was removed.

The retention policy also changed along the way. The first idea was to keep only two weeks; what shipped keeps daily files and moves older months to cold archives. See [D5](decisions/D05-verbatim-memory.md).

### Generation 3: GUI-hosted (10-25 to 11-05)

In July the need was "close the laptop and still reach them from my phone", so all agents shared one always-on backend service.

In October a new need appeared. I wanted the agents to use the **official client's native capabilities**, such as the browser and computer use, and a shared backend could not provide them. So each agent's runtime moved under that agent's own GUI on the host.

I insisted on the same rollout as before:

1. try it on Test first;
2. migrate in batches, accepting each agent on its own: local, remote, both messaging platforms, restart, recovery;
3. **10-29**: once all six instances were independent, retire the shared backend, keeping every existing main session;
4. **11-05**: adjust the launch chain once more to satisfy the code-signing checks of the computer-use tool.

The trade-offs are in [D3](decisions/D03-gui-hosted-runtime.md).

### The common pattern

The three generation changes had different causes but the same method:

> Test instance first → migrate in batches → accept each one → retire the old stack, keeping a recoverable copy

One more thing never changed: across three model providers and two platform moves, the agents, memory and workspaces came across intact every time. That was designed, not lucky; see [D9](decisions/D09-replaceable-model.md).

## 3. Timeline

| Date | Event |
| --- | --- |
| 03-17 | System, job search and research go live (OpenClaw) |
| 03-21 | Coding joins |
| Mar–Apr | Memory system goes from v0.1 to v3.1 |
| 04-29 | Research rebuilt |
| 07-27 | Decision to move to Codex with a lightweight memory |
| 07-31 | Router and MQElite pass joint acceptance; main agents start connecting |
| 08-01 | Test set up |
| 08-03 | MQElite v1.1.0 live; [truncated-memory incident](incidents/2026-08-03-truncated-memory.md) |
| 08-05 | OpenClaw retired |
| 08-14 | [Cold-resume timeout incident](incidents/2026-08-14-cold-resume-timeout.md); first cross-rotation acceptance |
| 09-08 | Life joins |
| 10-23 | [Main-session rotation failure](incidents/2026-10-23-rotation-failure.md) |
| 10-25 to 10-30 | All six instances move to GUI hosting, one by one |
| 10-29 | Shared backend retired |
| 10-31 | Read-only observatory goes live and finds a backup gap on its first collection |
| 11-05 | Launch chain adapted for computer use; self-reference bug in cleanup ordering fixed |
