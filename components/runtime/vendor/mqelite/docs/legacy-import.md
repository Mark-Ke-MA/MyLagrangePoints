# Legacy MQE import

Legacy import is always explicit and five-stage. Back up the real source before
any future production run.

When an older system stores one calendar month across multiple weekly tarballs,
do not commit those tarballs one at a time: an active MQElite archive generation
is monthly, so the later weekly commit would supersede the earlier one. First
use `scripts/consolidate_legacy_archives.py` to create one deterministic,
byte-preserving source containing all selected L2 members. The derived source
includes a content-free provenance manifest with every input archive and member
hash. Keep both the originals and the derived source through acceptance.

```text
python scripts/consolidate_legacy_archives.py \
  --source-dir WEEKLY_ARCHIVE_DIRECTORY \
  --loose-l2-root OPTIONAL_REALTIME_PERSONA_L2_ROOT \
  --output NEW_PROTECTED_COMBINED_TAR \
  --persona PERSONA
```

The optional loose root is recursively limited to `*_l2.json`. Identical dates
across an archive and the realtime store are deduplicated only when their bytes
match exactly; a same-date difference fails closed. Other personas, L0/L1,
logs, embeddings, markers, and staging products remain outside the source.

```text
mqelite legacy inspect --source FILE --mapping PERSONA --config CONFIG
mqelite legacy plan --source FILE --mapping PERSONA --plan-out PROTECTED_PLAN --config CONFIG
mqelite legacy import --source FILE --plan PROTECTED_PLAN --staging-only --config CONFIG
mqelite legacy verify --plan PROTECTED_PLAN --config CONFIG
mqelite legacy commit --plan PROTECTED_PLAN --config CONFIG
```

`plan-out` must be below that persona's protected root. Plans contain hashes,
dates, sizes, actions, and provenance—not paths or message bodies. The source
and each selected `*_l2.json` member are re-hashed after planning.

The reader ignores L0, L1, embeddings, logs, and markers. It never extracts a
tar to disk and never rewrites legacy JSON. Unknown nested fields and old
`status.trimmed` values are retained. Unsafe tar types, traversal, duplicate
names/dates, decompression limits, invalid UTF-8/JSON, missing core evidence,
and fuzzy persona mappings are rejected.

Conflict rules are deliberately simple: identical hashes skip; different
native-vs-legacy or legacy-vs-legacy content stops. An immutable month creates
a new staged generation that must supersede the active generation. There is no
automatic concatenation, merge, or deletion.
