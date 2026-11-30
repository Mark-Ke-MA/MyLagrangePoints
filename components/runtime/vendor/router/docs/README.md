# Documentation routes

Use the smallest route that answers the task. Historical phase reports under
`90-records/history/` are evidence, not the current operating contract.

## How do the owner and persona use the system?

1. [`../OWNER_AND_AGENT_GUIDE.md`](../OWNER_AND_AGENT_GUIDE.md)
2. [`30-codex-routers/FRONTEND_CAPABILITIES.md`](30-codex-routers/FRONTEND_CAPABILITIES.md)

## What exists right now?

1. [`00-governance/CURRENT_STATE.md`](00-governance/CURRENT_STATE.md)
2. [`90-records/VALIDATION_LEDGER.md`](90-records/VALIDATION_LEDGER.md)

## How is the whole system divided?

1. [`00-governance/TERMINOLOGY_AND_ROLES.md`](00-governance/TERMINOLOGY_AND_ROLES.md)
2. [`10-HomeHost-system/TOPOLOGY.md`](10-HomeHost-system/TOPOLOGY.md)
3. [`30-codex-routers/IMPLEMENTATION_ARCHITECTURE.md`](30-codex-routers/IMPLEMENTATION_ARCHITECTURE.md)
4. [`90-records/DECISION_LOG.md`](90-records/DECISION_LOG.md)

## Diagnose a service or frontend problem

1. [`00-governance/SECURITY_BOUNDARIES.md`](00-governance/SECURITY_BOUNDARIES.md)
2. [`60-operations/SERVICE_LIFECYCLE.md`](60-operations/SERVICE_LIFECYCLE.md)
3. [`60-operations/ROUTER_OPERATIONS.md`](60-operations/ROUTER_OPERATIONS.md)
4. [`30-codex-routers/CURRENT_REFERENCE_IMPLEMENTATIONS.md`](30-codex-routers/CURRENT_REFERENCE_IMPLEMENTATIONS.md)
5. [`80-testing/TESTING_AND_ACCEPTANCE.md`](80-testing/TESTING_AND_ACCEPTANCE.md)

Begin with repository-only evidence. Live status, runtime databases, platform
bindings and credentials require separate authorization.

## Understand threads, `main`, guardian and rotation

1. [`20-codex-homes/RUNTIME_AND_DAEMONS.md`](20-codex-homes/RUNTIME_AND_DAEMONS.md)
2. [`20-codex-homes/THREAD_MODEL.md`](20-codex-homes/THREAD_MODEL.md)
3. [`30-codex-routers/THREAD_PROTOCOL.md`](30-codex-routers/THREAD_PROTOCOL.md)
4. [`30-codex-routers/STATE_MACHINE.md`](30-codex-routers/STATE_MACHINE.md)
5. [`30-codex-routers/IMPLEMENTATION_ARCHITECTURE.md`](30-codex-routers/IMPLEMENTATION_ARCHITECTURE.md)
6. [`60-operations/FIRST_MAIN_INITIALIZATION.md`](60-operations/FIRST_MAIN_INITIALIZATION.md)

## Integrate canonical main history or MQElite

1. [`30-codex-routers/MAIN_EPOCH_HISTORY.md`](30-codex-routers/MAIN_EPOCH_HISTORY.md)
2. [`30-codex-routers/STATE_MACHINE.md`](30-codex-routers/STATE_MACHINE.md)
3. [`30-codex-routers/IMPLEMENTATION_SECURITY.md`](30-codex-routers/IMPLEMENTATION_SECURITY.md)
4. [`60-operations/DEVELOPMENT_AND_RELEASE.md`](60-operations/DEVELOPMENT_AND_RELEASE.md)
5. [`80-testing/TESTING_AND_ACCEPTANCE.md`](80-testing/TESTING_AND_ACCEPTANCE.md)

## Understand security or permissions

1. [`00-governance/SECURITY_BOUNDARIES.md`](00-governance/SECURITY_BOUNDARIES.md)
2. [`60-operations/PERSONA_PERMISSIONS.md`](60-operations/PERSONA_PERMISSIONS.md)
3. [`30-codex-routers/IMPLEMENTATION_SECURITY.md`](30-codex-routers/IMPLEMENTATION_SECURITY.md)
4. [`30-codex-routers/MEDIA_SECURITY.md`](30-codex-routers/MEDIA_SECURITY.md)
5. [`60-operations/LAUNCHAGENT.md`](60-operations/LAUNCHAGENT.md)

## Change code or prepare a release

1. [`60-operations/DEVELOPMENT_AND_RELEASE.md`](60-operations/DEVELOPMENT_AND_RELEASE.md)
2. [`80-testing/TESTING_AND_ACCEPTANCE.md`](80-testing/TESTING_AND_ACCEPTANCE.md)
3. [`60-operations/ROUTER_OPERATIONS.md`](60-operations/ROUTER_OPERATIONS.md)
4. [`90-records/DECISION_LOG.md`](90-records/DECISION_LOG.md)

## Locate persona and workspace responsibilities

1. [`40-codex-agents/PERSONA_SOURCE_OF_TRUTH.md`](40-codex-agents/PERSONA_SOURCE_OF_TRUTH.md)
2. [`20-codex-homes/RUNTIME_AND_DAEMONS.md`](20-codex-homes/RUNTIME_AND_DAEMONS.md)
3. [`50-CodexSpace/WORKSPACE_MODEL.md`](50-CodexSpace/WORKSPACE_MODEL.md)

## Continue formal persona migration

1. [`70-migration/READINESS_AND_PLAN.md`](70-migration/READINESS_AND_PLAN.md)
2. [`70-migration/NEW_PERSONA_DEPLOYMENT.md`](70-migration/NEW_PERSONA_DEPLOYMENT.md)
3. [`70-migration/FEISHU_BOT_SETUP.md`](70-migration/FEISHU_BOT_SETUP.md)
4. [`60-operations/FIRST_MAIN_INITIALIZATION.md`](60-operations/FIRST_MAIN_INITIALIZATION.md)
5. [`00-governance/SECURITY_BOUNDARIES.md`](00-governance/SECURITY_BOUNDARIES.md)
6. [`90-records/VALIDATION_LEDGER.md`](90-records/VALIDATION_LEDGER.md)

## Truth and maintenance rules

When sources disagree, use this order:

1. direct authorized read-only observation;
2. current executable configuration and tagged tested source;
3. `CURRENT_STATE.md` and `VALIDATION_LEDGER.md`;
4. target design;
5. historical reports.

Every material architecture change must update current state, validation
evidence, affected subsystem documentation and—when policy changes—the decision
log. Never store credentials, platform identifiers, task identifiers, message
content, raw sessions or private persona prose in this repository.
