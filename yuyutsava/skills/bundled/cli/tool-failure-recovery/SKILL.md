---
name: tool-failure-recovery
description: |
  Recovering from denied, blocked, or failed tool calls — permission
  denials, zone blocks, error statuses, timeouts, missing capabilities.
  Use when a tr_*/ws_*/vis_* result comes back status=denied or
  status=error, or a command keeps failing.
search_words: error broken stuck not working permission retry refused crash fix problem
---

## Pattern

1. **error** → read `error` + `hint`. Fix the call ONCE (bad path, missing
   param, wrong zone) and retry. If the retry fails too, stop: report the
   error text verbatim plus the hint, and what you'd need to proceed.
2. **denied** → the user or a rule said no, and that is the answer. Don't
   reach the same file, command or website with another tool, a script or a
   copy. Go on without it, or ask the user what they would like instead.
   A `[sandbox]` line in stderr is different: the command was stopped
   because it didn't say what it needs. Name it (delete=, hosts=, read=,
   all at once) and call again; the user is asked once.
3. **Timeout / hang** → report how far it got; offer to rerun in the
   background (start_async_task) rather than blocking the chat again.
4. Multi-step task with one failed step → finish the independent steps,
   then report exactly which step failed and why — never silently skip.

## Gotchas

- NEVER fabricate success or paper over a failure with "done!". The user
  trusts your report more than the result.
- Deliverables belong in the OUTPUT dir, which never asks.
- Repeated 4xx from a web tool → the query/site is the problem; switch
  tools (ws_tavily ↔ ws_exa ↔ tr_fetch_url) instead of retrying harder.
