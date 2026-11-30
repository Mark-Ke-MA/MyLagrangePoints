# Post-mortem · 2026-10-23 The first routine main-session rotation fails

[← Home](../../README_en.md) · [中文](../../docs/incidents/2026-10-23-rotation-failure.md)

## Summary

The System agent's main session was rotated as a routine operation for the first time, from generation 1 to 2. The rotation script unloaded the services and then timed out waiting, and its failure handling never loaded the services back, so the GUI went dark. With help from an external advisor agent, I reloaded the backend by hand and got back to the original main session.

The same day, two separate root causes were found. Failure recovery, pre-flight checks and fault-injection tests were added, and that evening the rotation to generation 2 was completed through the formal entry point.

| Item | Detail |
| --- | --- |
| Impact | Every entry point to the System agent was down for about 1 hour 20 minutes; no data lost, original main session intact |
| Recovery | Services reloaded by hand |
| Outcome | Formal rotation from generation 1 to 2 completed the same day, with handover accepted |

## Timeline (UK time)

| Time | Event |
| --- | --- |
| 18:50 | A release that only changed startup text was deployed; main session unchanged |
| ~18:52 | A one-off rotation script started: unload services → stop runtime → request rotation |
| ~18:58 | Timed out after waiting 360 seconds for readiness. The failure path did not reload services, so the backend, Router and proxy were all stopped; the GUI could not find its local socket and would not open |
| ~20:14 | With the external advisor agent's help I assessed the state: services unloaded, main session unchanged. I reloaded the launchd service by hand, the backend came back, and I was back in the original main session |
| Next | The external advisor agent wrote a handover listing the evidence, open questions and three script improvements; the System agent took over with read-only investigation |
| That evening | First root cause found → unified entry point fixed and deployed → shutdown recovery drill passed → second rotation attempt stopped at `created` for a different reason → second root cause found → fixed, deployed, old transaction closed out → formal rotation to generation 2 completed |

## Root causes

### Root cause 1: an incompatible config field, and no recovery after failure

1. The production config had a shared field (the path to an ingress digest key file) that the rotation controller's config struct did not know. The controller also rejected unknown fields, so parsing the config failed outright.
2. Parsing happens **before** the rotation transaction is created, so the Router database had no transaction record, which matched what was found.
3. Adding the production field to the original test config reproduced the `unknown field` error exactly; after the fix, the same test passed.
4. **What turned a small error into an outage** was the one-off script's failure path: it never reloaded the services, leaving everything unloaded.

The logs also showed an upstream 503 at about the same time. Nothing showed it caused the rejection, so the post-mortem does not list it as a cause.

### Root cause 2: the project check ran too early

After the first fix, the second rotation attempt stopped at `created`. Because the new unified entry point was already deployed, **contact was restored automatically** this time, with no outage.

- An isolated experiment showed that for about 5 seconds after a new session is created, reading back its project property returns empty; it is correct only after initialisation. The old code checked project consistency before initialisation and so misjudged a failure.
- The first hypothesis, that nothing could be read before initialisation, was refuted by an experiment with an ordinary conversation, and the speculative patch was withdrawn.
- The fix checks the project in the create response, checks the persisted project after initialisation, and checks again before committing the binding. A new regression test fails on the old code and passes on the fix.

## What changed

| Problem | Mechanism that came out of it |
| --- | --- |
| A failure left the system unloaded | **A single main-session entry point** that checks before stopping services, and on failure recovers from the formal binding in the Router database: **before commit, resume the old; after commit, resume the new**. Recovery never retries the rotation and never rewrites history |
| A failure took 360 seconds to surface | Exit as soon as a startup failure is detected; rejection logs name the stage |
| Config incompatibility only showed in production | A read-only config check (`main check`), run before stopping anything |
| The recovery path had only been tested with mocks | **A shutdown fault-injection drill**: really unload the services and stop the backend, inject a failure before the real rotation call, and check automatic recovery. All 8 checks passed; contact restored in about 3.2 seconds |
| A rescue tool can break along with what it rescues | Separate rescue entry points and quiesced checkpoints outside the restore scope; see [D7](../decisions/D07-out-of-band-rescue.md) |
| The main-session lifecycle needed failure coverage | 11 fault-injection tests: partial unload, rotation failure, interruption, recovery failure, committed new binding, and more |

## Collaboration

All three parties were involved:

- **Me**: assessed the situation and recovered by hand. Every deploy, drill and real rotation was run by me in the terminal, and I decided when to rotate again.
- **External advisor agent**: could see only the docs and logs I uploaded, not the source or the live system. It assembled the chain of evidence and four open questions, kept "known" separate from "inferred" (including that the 503 only coincided in time), and proposed three script improvements: reload services on failure, exit as soon as failure is detected, and run pre-flight checks before rotating. All three made it into the formal implementation.
- **System agent**: took over with read-only checks of the Router database, found both root causes, implemented the fixes, wrote the tests and kept the evidence.

## Lessons

- **One-off scripts are the most dangerous code.** They run once and nobody tests their failure paths. Every lifecycle operation now goes through one entry point with failure recovery.
- **Before any "stop, then change" operation, prove you can come back from the stop.** A fault-injection drill is more convincing than mock tests.
- **Correlation is not causation.** The 503 looked suspicious in time, but the evidence only supported recording it as unproven.
- **The second failure caused no outage**, which showed the first fix worked. That was its real acceptance test.

## Related code

- [main_lifecycle.py](../../components/runtime/src/lagrange_runtime/main_lifecycle.py), [docs/main-lifecycle.md](../../components/runtime/docs/main-lifecycle.md)
- [vendor/router/internal/maincontrol](../../components/runtime/vendor/router/internal/maincontrol/)
