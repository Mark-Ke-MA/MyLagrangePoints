# Post-mortem · 2026-08-14 A long session's cold resume times out

[← Home](../../README_en.md) · [中文](../../docs/incidents/2026-08-14-cold-resume-timeout.md)

## Summary

The Research agent's main session had grown long. One cold resume took 35.9 seconds, past the Router's fixed 30-second limit, so a valid recovery was judged a failure. The Router could not become ready, and the agent's memory for 08-11 to 08-13 was not written.

I set new timeout limits and approved the release. Once ready again, the three missing days were backfilled; the agent then made its first main-session rotation, and the next day I confirmed its memory joined the two generations in order. This was **the first production check of natural extraction across a rotation**.

| Item | Detail |
| --- | --- |
| Impact | The Research agent's messaging entry points were down; three days of memory were pending. Original sessions intact |
| Outcome | Release v2.3.1; three days of memory backfilled; first production rotation, accepted across generations |

## Timeline

| When | Event |
| --- | --- |
| 08-11 to 08-13 | The Router stayed not-ready; memory writes piled up |
| 08-14 | I ran an isolated timing probe: the cold resume took 35.9 seconds, over the 30-second limit |
| 08-14 | I set the limits to 180 / 180 / 300 seconds (two inner limits and one outer) and approved release v2.3.1. The System agent took part in diagnosis, code changes and builds |
| 08-14 | After a staged activation, all four agents were ready |
| 08-14 | 08-11 to 08-13 were backfilled with 42, 0 and 71 events. The middle day's 0 is a valid empty day, not a gap |
| 08-14 | Research's main session rotated from generation 1 to 2, and could immediately reach earlier memory through Recall |
| 08-15 | I checked the naturally generated memory for 08-14: generations 1 and 2 were joined in time order |

## Root cause

- 30 seconds was a fixed limit that assumed cold resume is always quick. But the longer the main session, the slower the cold resume: **session length and resume time are correlated**.
- After the probe itself succeeded, the Router was still not ready. A passing probe is not a recovered service; each needs its own acceptance.

## My calls in this incident

- **Widened the limit instead of removing it.** Waiting forever would hide real failures.
- **Treated rotation as the remedy for long sessions.** Session length was the underlying cause, and rotation brings the session back to a reasonable length.
- **Ran the parameter change, the memory backfill and the rotation as three separate steps**, each accepted on its own.

## What changed

- Timeout limits and the release record: v2.3.1.
- "Real zero" and "missing" are kept apart: an empty day is a valid formal record and must never be used to cover a missing source. This rule later went into the [observatory](../decisions/D08-read-only-observatory.md) too.
- The first production cross-generation extraction check became the baseline for every rotation since.

## Lessons

- **A timeout is an assumption.** Writing a fixed timeout into code also writes in an assumption about the system's size, and it breaks once the system grows.
- **A timeout is not a failure.** Here a valid recovery was judged a failure, which is exactly why the Router has "uncertain" states; see [D4](../decisions/D04-intent-before-submit.md).

## Related code

- [vendor/router/internal/codexapp](../../components/runtime/vendor/router/internal/codexapp/): backend client and timeouts
- [vendor/router/internal/maincontrol](../../components/runtime/vendor/router/internal/maincontrol/): guardian and rotation
- [docs/router-main-history-contract.md](../../components/runtime/vendor/mqelite/docs/router-main-history-contract.md)
