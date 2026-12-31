# ADR-008 — In a chat, subagents work in the background and the agent stays free to talk

**Status:** Accepted by the owner on 2026-12-31 and implemented on `fix/1.0.0-background-tasks`.
**Requires:** ADR-001 (every agent is built from a profile), ADR-004 (policies, not framework middleware)
**Replaces:** the shared background host of the terminal chat, and the queue of typed messages

---

## Context

A user asked the terminal chat for parallel background work. Three subagents started, and nobody could
talk to the agent until they were done. Ctrl+S stopped all three; the agent left the question unanswered
and started them again. Their replies were cut at 4,000 characters.

| Cause | |
|---|---|
| A terminal chat had background subagents only while the daemon ran, so its agent took `task`, which waits | `background_wanted` |
| Offered both kinds, a model can still take the one that waits | both were bound |
| A typed message waited for the end of the turn | the REPL did not read during one |
| An interrupted call was reported as "did NOT run … call the tool again" | `conversation/repair.py` |
| Nobody told the agent in a terminal that a task was done | only the daemon had a completion sink |

## Decision

1. **In a chat, a subagent that can work in the background only works there.** `task` stays for subagents
   that have no background form. A one-off command and a piped chat keep `task`: nobody is there to come
   back to.
2. **A terminal chat's host is its own.** It runs in the chat's folder with the chat's permissions, and ends
   with the chat, which asks before it stops anything. The daemon's host is the daemon's.
3. **One inbox per conversation** (`policy/builtin/inbox.py`) takes what the user says while the agent works
   and what background tasks bring back. `InboxPolicy` hands it to the model before its next step. Nothing is
   stopped for the agent to hear something new. What a stopped turn took and did not save is put back.
4. **A group wakes its conversation once.** Tasks started in one turn belong together, for each wake-up is a
   model call over the whole conversation. A person sees each result at once, and what they write in between
   takes along what is there.
5. **An agent's words are never shortened**, on screen or on the way to another agent. Longer than 40,000
   characters, a reply is stored and read in parts.
6. **Interrupting stops the agent's own step** and nothing else, and the note about it says what is known: the
   call may have done part of its work, and the user's new message comes first.

## Alternatives

| | Why not |
|---|---|
| Tell the model in the prompt to prefer the background kind | It was told, and took the other one |
| Attach the terminal chat to a running daemon's host, as before | Its subagents then work in the daemon's folder with the daemon's permissions, and behave differently depending on whether the daemon runs |
| Wake the agent for every finished task | Three tasks would be three model calls over the whole conversation |
| Stop the turn when the user writes | It kills a running tool call, and lost the subagents' work |

## Consequences

- A chat's background tasks no longer show in the desktop app's Tasks, and end when the chat is closed.
  Work that should outlive a chat belongs to the daemon (`orch_submit`).
- In the app a message added to a running turn stays in the text box's banner until the agent has read it. If
  the turn ends first, it is sent as a message of its own.
