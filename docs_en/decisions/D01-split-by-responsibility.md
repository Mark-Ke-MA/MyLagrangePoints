# D1 · Split agents by clusters in the space of needs

[← Design decisions](README.md) · [中文](../../docs/decisions/D01-split-by-responsibility.md)

## Context

I do several very different kinds of work at once:
- **Research writing**: long threads where sources matter;
- **Research code**: data processing and analysis, where writing the code requires understanding the science behind it;
- **Job search**: private material and a cyclical rhythm;
- **Everyday errands**: small, but never-ending;
- **Maintaining this system itself**: the part closest to software engineering.

Give all of it to one assistant and its context fills with unrelated work, while its permissions have to be set wide enough for the most demanding task. Split too finely, though, and that has costs as well.

## Two kinds of cost

| Too fine | Too coarse |
| --- | --- |
| More traffic between agents: handover and coordination costs rise | Each agent carries more cognitive load, and token cost rises with it |
| More to run: every extra agent adds a runtime, a maintenance chain and backups | Unrelated context dilutes the relevant, and answers get worse |
| More disk: sessions, memory and backups are all per agent | Permissions can only be as narrow as the widest need |

The two pull against each other. Deciding the split means balancing them.

## The principle: clusters in the space of needs

Plot every piece of work and every errand in my life as a point in a high-dimensional parameter space, and the scatter plot shows several fairly separate clusters (populations, or blobs). **A cluster's density sets the cognitive load of handling it.**

My rule:

1. **Each dense cluster gets its own agent.**
2. **Sparse clusters and scattered points are grouped by how close they are, and one agent covers the group.**
3. **Shared coverage has a limit.** For any agent, mean density × dispersion must stay below a threshold. Past that, the agent has to undergo mitosis.

```text
     the space of needs (schematic)

       ●●●●              ·         ·
      ●●●●●●  ← dense: one agent
       ●●●●                ·  ·
                    ·              ← sparse, scattered: grouped by distance, one agent covers them
   ◐◐◐                ·
  ◐◐◐◐◐  ← sparse at first, then dense → over the limit → mitosis
   ◐◐◐
```

![The space of needs (schematic)](../../assets/diagrams/demand-space.svg)

<sub>Synthetic data, for illustration only.</sub>

### A real case of mitosis: where Life came from

Early on, the job search was quiet, and Pathway handled my everyday errands as well as job hunting. Neither cluster was dense, so covering both was manageable.

Then the job search hit its peak and that cluster became dense fast. Keeping the errands on Pathway as well would have pushed mean density × dispersion past the limit. So the errands split off to a new agent: Life, which joined on 09-08.

## In practice: a Monte Carlo survey of the space

That is the aim in theory. In practice I cannot see what my space of needs looks like or how its density is distributed. So the way the team formed is really **a Monte Carlo survey of my needs**:

- **Creating an agent** is placing a sample point: I guess there is a cluster here.
- **After a while of use** it becomes clear whether the region is really dense or actually sparse.
- **Wrong guesses are retired.** The design and entertainment roles I tried in March were archived; those regions were not as dense as I thought.
- **When a cluster changes shape, the split is redrawn.** The research role was rebuilt in April; Life split off from Pathway.

So the table of joins and retirements in the [story](../story.md) is not an org chart drawn in advance. It is the sampling log of that survey.

## The current split

| Agent | Cluster | Notes |
| --- | --- | --- |
| System | Maintaining this system | The most software-engineer-like of the six: architecture, facility code, operations |
| Research | Research writing | Papers, literature, concepts, and discussing science with me |
| Coding | Research code | Developing and maintaining data processing and analysis code; needs to understand the science and the physics |
| Pathway | Job search and career | Needs to understand both research and code experience |
| Life | Everyday errands | Split off from Pathway |
| Test | Outside the space of needs | A test instance that serves the system itself |

System and Coding both write code, but they sit in different parts of the space. System is closer to a software engineer. Coding and Research are more like two sides of one scientist, one writing analysis code and the other writing papers. System architecture code never goes to Coding.

## Consequences

- **Benefits:**
  - each agent has clean context and a clear remit;
  - permissions can be tiered by role; System, for example, can diagnose, but does not read other agents' work files;
  - one agent failing does not drag the others down.
- **Costs:**
  - agents need collaboration protocols, hence handover mailboxes, per-workspace STRUCTURE/WORKFLOW rules, and a shared team source;
  - upkeep grows linearly with the number of agents, which later pushed towards unified releases and one maintenance chain.

## Verification

The team has run stably for 259 days. In the last 30 days the five main agents' main sessions received 1,208 messages from me in total, about 40 a day.

## Limits

- Density and dispersion are judged from experience, not actually measured.
- The split reflects one person's needs, not a general template.
- Agents hand work over through files, not in real time, so cross-cutting work still needs me to orchestrate it.
