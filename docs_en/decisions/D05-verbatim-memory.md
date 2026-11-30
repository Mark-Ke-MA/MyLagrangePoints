# D5 · Archive memory verbatim with a rebuildable index; no summaries, no vectors

[← Design decisions](README.md) · [中文](../../docs/decisions/D05-verbatim-memory.md)

## Context

The first-generation system had a home-made local memory system, MemoquasarEterna. It had three layers and went from v0.1 to v3.1 in two months. It kept getting heavier, with layers, summaries and embeddings to maintain, and it was tightly bound to the platform underneath.

On 07-27 I noticed that most of the continuity of long-term collaboration already lived in **workspace documents that could move with us**. All the memory system really had to do was let an agent **find the original words** when it needed them.

## Options considered

1. **Keep layered summaries and vector retrieval**: strong semantic recall, but summaries are model-generated, lose information and cannot be verified; expensive to maintain.
2. **Rely only on the platform's built-in memory**: little effort, but opaque, and it cannot move with us to another platform.
3. **Store the conversation verbatim, with lexical search**: deterministic, verifiable and reproducible, at the cost of recall depending on keywords.

## Decision

Option 3: MQElite. I proposed this direction and drove it through:

- **No model is called on write.** Using the generation time ranges the Router recorded, it selects the main sessions, reads the persisted visible conversation, and writes it verbatim into daily L2 files. Voice messages contribute their transcripts, de-duplicated.
- **Originals and index are separate.** L2 files are the authoritative originals; the SQLite FTS5 index can be rebuilt from them. Queries are read-only, and a broken index is never silently rebuilt.
- **Hot and cold tiers.** The first idea was to keep two weeks. What shipped: once a whole month leaves the hot window, it is packed losslessly into a monthly archive with a manifest and hash checks, and a pointer decides which version is current.
- **Writes can be recovered.** The daily file is committed first, then the ledger. If the ledger update fails, a rerun repairs it without losing the committed file.
- **Recall is bounded.** Three read-only lookups (keyword, recent, close reading by date), each capped in number of results and characters.

## Consequences

- **Benefits:**
  - memory is evidence that can be checked word for word, not a model's retelling;
  - the same input rerun gives the same output;
  - memory is plain files, so it moves to another platform unchanged.
- **Costs:**
  - recall depends on keywords, so agents have to learn to search with short anchors rather than whole questions;
  - tool-call details and media are not kept.

## Verification

- Acceptance after the 08-03 incident covered in-flight turns, interruption, inserted input and abnormal backend exit. Reruns were idempotent and the missing tail was recalled. See the [post-mortem](../incidents/2026-08-03-truncated-memory.md).
- When the writer was upgraded on 09-08, a historical comparison across 4 agents, 12 memory days and 280 excerpts matched byte for byte.
- The release history runs from 0.1.0-rc.1 to the current 1.1.1; see [docs/](../../components/runtime/vendor/mqelite/docs/).
- All 177 tests pass.

## Code

- [src/mqelite/storage/reconcile.py](../../components/runtime/vendor/mqelite/src/mqelite/storage/reconcile.py): recoverable writes
- [src/mqelite/index](../../components/runtime/vendor/mqelite/src/mqelite/index/), [src/mqelite/recall](../../components/runtime/vendor/mqelite/src/mqelite/recall/): index and retrieval
- [src/mqelite/archive](../../components/runtime/vendor/mqelite/src/mqelite/archive/): cold archives

## Limits

No semantic search. Hashes check integrity; they are not signatures. Character limits are not token limits.
