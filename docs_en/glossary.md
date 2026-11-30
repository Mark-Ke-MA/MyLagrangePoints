# Glossary and names

[← Home](../README_en.md) · [中文](../docs/glossary.md)

## Terms

| Term | Meaning |
| --- | --- |
| **agent** | A long-running role, made of instructions, a main session, memory and a workspace |
| **main session (main)** | Each agent's one current long-running conversation |
| **generation / rotation** | Which generation a main session is in, and the act of moving to the next one |
| **fork** | A conversation branched off the main session, inheriting its context at that moment and then developing on its own |
| **sub-agent** | A worker sent out for a specific task |
| **handover (handoff)** | A file that brings results from a fork, a sub-agent or another agent back to a main session |
| **Router** | Message routing and main-session binding service |
| **MQElite** | Verbatim conversation archive and retrieval: daily L2 files, monthly cold archives, FTS5 index, Recall tools |
| **L2** | The daily memory file, the authoritative original |
| **Recall** | Read-only tools agents use to look up past conversations |
| **GUI-hosted** | Each agent's runtime is hosted by that agent's own official client GUI |
| **checkpoint** | An archive taken with services stopped, giving a clean restore point |
| **rescue** | Rescue tooling kept outside the restore scope, so it still works when the system is broken |
| **host / laptop / external drive** | The Mac mini at home / the MacBook I carry / the host's external SSD |
| **owner** | The system's owner and user: me |

## Agent names

Publicly, the six agents go by their roles. Internally each has a code name taken from characters in the game *Arknights*, whose characters also inspired their personalities and colours. No character artwork is included in this repository.

| Role name | ID in code | Remit |
| --- | --- | --- |
| System | `system` | Coordinating and maintaining the system |
| Pathway | `pathway` | Job search and career planning |
| Research | `research` | Research writing and discussion |
| Coding | `coding` | Research code: data processing and analysis |
| Life | `life` | Everyday life |
| Test | `tester` | Test instance |

Test uses the ID `tester` in code so it is not confused with tests.

There are some internal nicknames too: the main session is the "core self", forks are "cat hairs" (猫毛), and the six roles were once organised like the cabinet and six ministries of an imperial court. These are used internally only.

**MyLagrangePoints** is named after the Lagrange points, the five places where a small body can co-orbit stably with two large ones. Each of the five main agents takes one, and the test agent sits outside the orbit. (Strictly speaking, L1–L3 are unstable equilibria, so this is an Easter egg, not a metaphor.)

Acknowledgement: character concepts are inspired by *Arknights* (Hypergryph). This is an unofficial, non-commercial personal project.
