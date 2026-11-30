# MQElite 0.2.0 RC3

RC3 makes Router migration baseline semantics usable without inventing a
complete first day. A new explicit `mqelite bootstrap` command writes only the
authoritative suffix from Router's exact `available_from_unix_ns` to a bounded
snapshot. The L2 carries exact, strict `router_bootstrap_partial` provenance and
can be revised forward until the 03:00 memory-day close.

Ordinary native days still require complete Router coverage. Native dates before
the first partial day are skipped instead of fabricated. Legacy/OpenClaw L2
inspection, byte-preserving import, archives, index rebuild, and recall remain
independent of Router chronology, so historical L2 predating Router continues
to work.

The release adds strict schema validation plus baseline, DST-short/DST-long,
gap, dry-run, write, revision, recall, and legacy regression tests. Scheduler
and MCP integrations remain disabled, and live canary work remains limited to
`test-beta`.
