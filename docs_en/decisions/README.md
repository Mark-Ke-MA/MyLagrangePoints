# Design decisions

[← Home](../../README_en.md) · [中文](../../docs/decisions/README.md)

Each record follows the same structure: **context → options considered → decision → consequences → how it was verified → limits**. This is the common ADR (Architecture Decision Record) format. It records not only what was done, but why the alternatives were not.

| # | Decision | Key trade-off |
| --- | --- | --- |
| [D1](D01-split-by-responsibility.md) | Split agents by clusters in the space of needs | Coordination, upkeep and disk cost vs cognitive load and token cost |
| [D2](D02-protected-main-session.md) | One protected main session per agent | Long-term continuity vs context bloat |
| [D3](D03-gui-hosted-runtime.md) | Move from a shared backend to GUI-hosted runtimes | Native capabilities and fault isolation vs per-instance upkeep |
| [D4](D04-intent-before-submit.md) | Record intent before submitting; separate execution from delivery | No duplicate execution vs complexity and manual reconciliation |
| [D5](D05-verbatim-memory.md) | Archive memory verbatim, no summaries | Verifiable and reproducible vs semantic recall |
| [D6](D06-guarded-cleanup.md) | Cleanup must pass three gates | Storage cost vs the risk of deleting the wrong thing |
| [D7](D07-out-of-band-rescue.md) | Out-of-band rescue and quiesced checkpoints | Recoverability vs one more toolset to maintain |
| [D8](D08-read-only-observatory.md) | Read-only observation; missing is not zero | Observability vs privacy and intrusiveness |
| [D9](D09-replaceable-model.md) | A replaceable model and platform | No lock-in, portable team vs maintaining the adapter layer |
