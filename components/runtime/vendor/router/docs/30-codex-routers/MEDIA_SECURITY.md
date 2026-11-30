# Media security and lifecycle

Both validated adapters give Codex a local image path as native image input.
They do not OCR the image into text first.

## Accepted test formats

- JPEG
- PNG

Telegram photos and whitelisted image documents converge on the same pipeline.
File extension and declared MIME are only classification hints. Actual bytes
must pass content detection and image decoding.

## Controls

- transport/local byte limit: 20 MiB;
- maximum side: 16,384 pixels;
- maximum decoded pixels: 40 million;
- persona cache quota: 512 MiB;
- global cache quota: 2 GiB;
- media TTL: seven days;
- incomplete-file TTL: one hour;
- startup and hourly sweep;
- active-turn lease prevents eviction during model use;
- directories `0700`, files `0600`, symlinks forbidden;
- message identifiers are hashed before becoming cache directory names.

Unsupported or invalid binaries are not sent to Codex. Logs record only
content-free status such as download/validation success or failure.

## Storage role

`~/.codex-router/media/<persona>/` is transport cache, not durable research
storage. A long-lived artifact must be deliberately copied into an approved
CodexSpace location with provenance and owner intent.

Do not manually remove media while a turn is active. Prefer the sweeper; for
incident cleanup, stop the relevant adapter, confirm no active lease/process,
inspect metadata, then use a recoverable quarantine step.
