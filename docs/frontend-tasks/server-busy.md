# Frontend task: a 503 `server_busy` during traffic spikes

English | [日本語](server-busy_JP.md)

**Backend change:** `docs/bugs.md` #38 (branch `fix/api-stall-under-load`).
**Type:** not breaking. Without this task the fan sees the generic error message.

Any route can now answer **503** `{"detail": ..., "code": "server_busy"}` with `Retry-After: 1`
when the server queued the request for 10 s during a spike (for example a popular ticket sale).
Nothing was done: no order, ticket or payment was created.

- Add a translation for `server_busy` (en/ja), e.g. "The site is very busy right now. Please try
  again in a moment." `src/services/apiError.js` already picks the message by code.
- Optional: for idempotent reads, retry once after `Retry-After`. Don't auto-retry checkout: the
  fan should press the button again (a new idempotency key is fine, since nothing was created).
