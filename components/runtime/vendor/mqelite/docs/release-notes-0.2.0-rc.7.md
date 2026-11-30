# MQElite 0.2.0 RC7

RC7 completes the lossless lifecycle layer without enabling unattended
cleanup. It adds an explicit two-phase monthly archive operation:

```text
mqelite archive plan --as-of YYYY-MM-DD --plan-out PROTECTED_PLAN --config CONFIG --json
mqelite archive apply --plan PROTECTED_PLAN --config CONFIG --json
```

Planning is content-free and writes only below the persona root. A complete
month is eligible only when its last memory date is strictly older than
`as_of - hot_window_days`, every calendar date exists, and the ready index
matches every source hash. Existing active archives may supply the unchanged
base of a revised month; hot days become explicit overlays in a superseding
generation.

The plan fixes the persona, runtime version, cutoff, current generation,
source member hashes, and the deterministic tar/manifest hashes. Apply rejects
stale evidence. It commits and verifies the immutable archive, rebuilds and
checks the derived index, and only then removes byte-matching hot files.
Interruption after commit is lossless and the same plan is safely rerunnable.
Old archive generations are never deleted.

RC7 does not add archive apply to the shared scheduler. Production activation
remains a separately reviewed operator decision after the test-beta gate.
