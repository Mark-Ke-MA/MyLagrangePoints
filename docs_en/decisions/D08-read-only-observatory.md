# D8 · A read-only observatory: counts only, and missing is not zero

[← Design decisions](README.md) · [中文](../../docs/decisions/D08-read-only-observatory.md)

## Context

Six agents run and maintain themselves separately. To know whether everyone was healthy, I used to check each one's status in turn. I wanted one page that showed it all at a glance: who is online, whether maintenance succeeded, whether backups were delivered, and how much each agent has been used lately.

But that page must not become a new risk. It must not read conversation content, must not trigger maintenance, and must not draw misleading charts when data is missing.

## Options considered

1. **Have the system agent report periodically**: uses up the agent's context, and the reports themselves are not reliable.
2. **Read each agent's databases directly to build the page**: the most information, but intrusive and a privacy risk.
3. **A separate read-only collector plus a web page**: collect only counts and metadata into a summary with no content; the page reads only that summary.

## Decision

Option 3. I set the requirements and the layout: five conversation curves on one axis, with colours, ordering and sampling specified. Agents did the design and implementation, and I did the acceptance testing.

- The collector runs every 60 seconds. It opens the Router database read-only and takes only generations and grouped counts, never message content.
- Character counts are taken from a private copy of the retrieval database, queried read-only, returning only numbers.
- **Missing, provisional, not-yet-born and a real zero are all shown differently.** Today's numbers are provisional and replaced by formal memory once the day closes.
- The page listens on localhost only and reaches the laptop over a private network. Refreshing it never triggers collection or maintenance.
- The deploy script prints a plan by default and acts only with `apply`.
- A built-in **demo mode** shows the full interface with synthetic data, safe to screenshot and publish.

## Consequences

- **Benefits:** it paid off on day one. Its first collection showed that four agents' backups were missing an IPC exclusion; after the fix, delivery passed.
- **Costs:** the observatory itself is not in any agent's backup. Its summaries can be rebuilt from the sources, but its install history and logs cannot.

## Verification

- 19 Python tests plus 3 Node semantic checks.
- The data contract is in [DATA_CONTRACT.md](../../components/observatory/DATA_CONTRACT.md).

## Code

- [collector.py](../../components/observatory/collector.py), [turn_lengths.py](../../components/observatory/turn_lengths.py), [server.py](../../components/observatory/server.py)
- [web/](../../components/observatory/web/)

## Limits

The summary contains no conversation text, but activity by time of day still reflects the owner's routine. Public material therefore uses only demo mode or aggregate numbers.
