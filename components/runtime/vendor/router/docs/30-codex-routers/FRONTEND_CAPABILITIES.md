# Frontend capability matrix

Observed as of 2026-07-30:

| Capability | Laptop Codex GUI | Telegram test | Feishu test |
|---|---|---|---|
| Same Beta canonical task | Proven | Proven | Proven |
| Text | Native | Proven | Proven |
| Image | Native | Proven JPEG/PNG | Proven JPEG/PNG |
| Image + text in one turn | Native | Proven via caption | Client sends separate events |
| Multiple images | Native UI capability | Adapter supports bounded album batch; cross-poll aggregation not yet proven | Not validated |
| Remote without Laptop active | No; Laptop is client | Proven | Proven |
| Distinct bot name/avatar | Not persona-oriented sidebar presentation | Yes | Yes |
| Independent work tasks | Native Codex task/fork UI | Permanently bound to `main` | Permanently bound to `main` |
| Interaction mode | Formal/native | Quick bridge mode | Quick bridge mode |
| Model/reasoning/service tier | Selected in GUI | Inherits current protected-main profile | Inherits current protected-main profile |
| Mainland-China accessibility | Depends on OpenAI/network environment | Operationally risky | Preferred domestic-access fallback |

## Interpretation

- A frontend limitation must not be mistaken for a backend/persona limitation.
- Multiple frontends may bind to one logical thread even though their visible
  chat histories differ.
- Feishu's tested client emits an image and following text as separate turns.
  The router currently preserves that event boundary.
- Telegram can deliver a JPEG/PNG as a photo or original-file document. Both
  forms pass the same byte and image validation before native Codex input.
- Codex GUI needs no media bridge for its native image input.
- Router adds compact trusted per-turn context to authenticated bridge input:
  `src=telegram;mode=quick` or `src=feishu;mode=quick`. This context is not
  owner-authored message text and does not widen permissions.
- Quick mode asks the persona to keep ordinary platform work concise and within
  a ten-minute soft target. Router enforces a twenty-minute hard turn limit.
  Native GUI turns bypass Router and are not subject to that limit.
- Before every bridge turn, Router resumes the protected `main` and applies
  that task's current model, reasoning effort and service tier to `turn/start`.
  Telegram and Feishu do not provide their own selectors.
- Test-beta live-proved that changing the main's GUI selectors without sending
  a GUI message was visible through app-server resume and inherited by the
  next Telegram/Feishu turns.
- Text above the bounded bridge input size is rejected as one unit and replaced
  by an explicit model-visible notice; it is never silently truncated into a
  different request.

## Still to evaluate

- same-thread simultaneous turns and user-facing conflict behavior;
- edits, recalls, reactions, cards/buttons;
- PDF, files, audio, and video;
- notification semantics across devices;
- long-term operational risk and mainland-China network fallback.
