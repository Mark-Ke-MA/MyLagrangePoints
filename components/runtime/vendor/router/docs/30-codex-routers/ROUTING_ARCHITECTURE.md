# Router architecture

## Routing key

Target endpoint mapping:

```text
platform + bot/account + chat_id + optional topic/thread_id
  -> persona_id + protected main
```

Examples:

```text
Telegram private chat -> system/main
Feishu private chat   -> system/main
```

An inbound topic/thread value may be retained as origin/reply metadata, but it
does not select another Codex task. Workspace/cwd is execution context, not
persona identity and not a routing key.

## Required router core

- validated persona registry;
- endpoint registry;
- protected logical thread alias registry;
- one ordered queue and active-turn lease per thread;
- idempotency journal;
- durable platform-delivery outbox;
- origin-endpoint reply metadata;
- restart recovery;
- content-free health and audit records.

Frontend adapters normalize events and authenticate endpoints. They must not
independently invent a new main thread.

## Reply behavior

The backend thread context is authoritative; frontend visual history is not.
By default, a final reply returns to the endpoint that originated the turn.
Telegram and Feishu always continue the persona's protected `main`.

## Independent-task boundary

The Router does not reproduce Codex's native multi-task UI. The owner creates,
forks and manages independent work tasks in Laptop. Natural-language
summary/handoff is sufficient for returning conclusions to `main`; no durable
main-inbox or semantic thread-index protocol is currently planned.

## Security

Authenticate before parsing or downloading. Never route from message body,
workspace name, or guessed persona identity. Never allow one persona registry
entry to read another persona's `CODEX_HOME` or protected source by default.
