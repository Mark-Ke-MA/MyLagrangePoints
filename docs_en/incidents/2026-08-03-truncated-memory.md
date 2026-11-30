# Post-mortem · 2026-08-03 A day's memory file cut short

[← Home](../../README_en.md) · [中文](../../docs/incidents/2026-08-03-truncated-memory.md)

## Summary

Three days into the new platform, MQElite v1.1.0 went live. Looking at the Pathway agent's memory file for the previous day (08-02), I found it simply stopped part-way through.

The agent traced the cause to timestamp handling and planned a small patch. I turned it into a lifecycle acceptance workstream. In the end only the two affected daily files were revised, reruns were idempotent, and the missing tail could be recalled.

| Item | Detail |
| --- | --- |
| Impact | Two agents' (System, Pathway) memory for 08-02 was incomplete; the original sessions were intact, so no data was lost |
| How it was found | I inspected the daily file by hand |
| Outcome | Two daily files revised precisely; lifecycle semantics completed; reconcile-and-rerun became the standard acceptance method |

## Root cause

The writer validated each turn's timestamp before filtering by date. A turn **still in progress** had no completion time yet, so validation failed, which left the earlier daily file incomplete.

The deeper problem was an assumption that every assistant output has a completion time. Real turns get interrupted, receive inserted input, are cut off by restarts, or span a main-session rotation.

## What we did

1. **Widened the check.** After finding Pathway's problem, I asked for System to be checked as well. System's file for the same day was affected too.
2. **Turned the patch into a workstream.** Once the agent had located the timestamp handling, I did not accept fixing just that spot. I listed the scenarios that had to be covered:
   - a turn in progress;
   - manual interruption;
   - new input inserted mid-turn (steering);
   - repeated interruption and recovery;
   - abnormal backend exit.
3. **Accepted on Test.** I ran each scenario myself on the test instance and in the GUI, and confirmed that a missing timestamp should lower precision locally rather than invalidate a whole day.
4. **Revised precisely.** The two original daily files were first copied to a no-overwrite rollback evidence directory, then only 08-02 was revised. Afterwards System had 283 events and Pathway 107.
5. **Idempotent rerun.** Extracting the same input again returned `changed=false` and `state_repaired=false`.
6. **Recall check.** Pathway recalled the previously missing part in normal conversation; System's exact lookup for 00:00–03:00 returned 17 bounded results.

## What changed

- **v1.1 lifecycle semantics**: interrupted text that is evidenced is kept, but no completion time is invented; ordinary completed turns are still validated strictly; recall precision follows source precision.
- **Reconcile-and-rerun became the standard acceptance method**: keep rollback evidence, revise precisely, then prove with an idempotent rerun that the revision is deterministic.
- At the time, acceptance recorded 162 offline tests passing, plus canary runs on the real lifecycle.

## Lessons

- **The most valuable acceptance scenarios are the abnormal ones.** Normal conversation does not reveal the problem; interruptions, interjections and crashes do.
- **Before fixing one place, ask what else is broken.** Checking System as well found a second damaged file.
- **Fixing the data and fixing the code are two jobs.** Once the code is fixed, historical data still has to be reconciled, evidenced and accepted separately.

## Related code

- [src/mqelite/storage/reconcile.py](../../components/runtime/vendor/mqelite/src/mqelite/storage/reconcile.py)
- [docs/turn-lifecycle.md](../../components/runtime/vendor/mqelite/docs/turn-lifecycle.md), [docs/release-notes-1.1.0.md](../../components/runtime/vendor/mqelite/docs/release-notes-1.1.0.md)
