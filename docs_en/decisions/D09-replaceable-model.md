# D9 · A replaceable model and platform: the team is mine, the model is an adapter layer

[← Design decisions](README.md) · [中文](../../docs/decisions/D09-replaceable-model.md)

## Context

Models get new generations, prices and policies change, and a provider's service may not be available in a given region. If a long-running team keeps its identity, memory and ways of working inside one vendor's platform, then when the platform changes, the team starts over.

**Not being tied to any one model or platform is the reason I built this system myself.**

## Options considered

1. **Lean fully on one platform's hosted agents and memory**: easy, but identity, memory and workflows are locked into someone else's format.
2. **Write my own agent loop, tools and sandbox from scratch**: no lock-in, but a lot of reinvention, and hard to keep up with progress in the models and tools themselves.
3. **Let upstream provide the model, agent loop, tools and sandbox; keep the team's long-term assets as platform-neutral plain files; separate the two with one adapter layer.**

## Decision

Option 3. First, be clear about what is mine and what is a replaceable layer:

| Portable: mine | Replaceable: adapter layer |
| --- | --- |
| Each agent's identity and rules: plain-text sources, assembled into whatever instruction file the platform needs | Runtime adapter connecting the model and the client |
| All memory: verbatim daily JSON files; the platform's built-in memory is never the authority | Messaging-platform adapters (Telegram, Feishu) |
| Workspace and handover protocols: Markdown | Platform-specific native capabilities such as browser and computer use |
| Maintenance, backup and rescue procedures and handbooks | |

Concrete rules:

- **Identity is not hard-coded into the platform.** Instructions are assembled from a personal source plus a shared team source; moving platforms only changes where and in what format they are written. See [persona-assembly](../../components/persona-assembly/).
- **No model is called when writing memory.** The original words are archived, with no dependence on any vendor's summaries or vectors, so old memory stays readable and searchable after a model change. See [D5](D05-verbatim-memory.md).
- **Platform integration is layered.** The Router's messaging adapters are separate from its core state machine; adding or replacing a platform only touches an adapter.
- **The handbook has an exit route.** The rebuild guide has a section for "must change model or product": first extract each agent's identity, work material, all memory and not-yet-archived history offline, then rebuild and verify on the new host.

## Consequences

- **Benefits:** both model and platform have changed, and the team never started over.
  - **Three model providers so far**: in the OpenClaw era, GLM via OpenRouter, then MiniMax from 03-20, then OpenAI after the move to Codex in July.
  - **Two platform moves**: OpenClaw to Codex in July; a shared backend to one runtime per agent in October.
  - Each time, agents, memory and workspaces came across intact. The old memory system's daily files were imported byte for byte.
- **Costs:**
  - the adapter layer is mine to maintain and must be re-verified on every platform change;
  - platform-specific native capabilities (such as browser control) can only enter through the adapter layer. Using them adds a dependency, but one confined to that layer; see [D3](D03-gui-hosted-runtime.md);
  - some platform conveniences (such as built-in memory) cannot be the source of truth.

## Verification

- The three model switches and two platform moves all have records and acceptance from the time; how the moves were run is in the [story](../story.md).
- The memory write and retrieval code depends on no model API; all 177 tests pass.

## Limits

- Moving to another vendor is not free: the runtime adapter must be rewritten and re-verified, and tool capabilities differ between platforms.
- The exit route is written into the handbook, but a full move to another model vendor has not been rehearsed end to end.
- The current runtime is closely tied to the official client, a cost accepted deliberately in exchange for native capabilities.
