# Security Policy

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Report it privately through GitHub's
[private vulnerability reporting](https://github.com/Abhinav210310453045/YUYUTSAVA-backend/security/advisories/new)
— the *Security* tab → *Report a vulnerability*. That opens a private thread
visible only to the maintainer.

Useful things to include: what an attacker can do, the conditions required, and
a reproduction if you have one. Please say whether you intend to disclose
publicly and on what timeline.

This is a single-maintainer beta project, so please be realistic about
response times. You will get an acknowledgement; a fix depends on severity and
on how much of the design has to move.

## Supported versions

Only `main` is supported. There are no maintained release branches yet, and
no backports.

---

## Threat model — read this before reporting

YUYUTSAVA is an agent that **runs shell commands and reads and writes files on
your machine, by design**. A large class of behaviour that would be a
vulnerability in ordinary software is the entire point of this one.

**Not vulnerabilities:**

- The agent executing a shell command you asked it to execute.
- The agent reading or writing files inside its workspace.
- What a command does that the user allowed outside the sandbox.
- A model being talked into doing something unwise by the user driving it. If
  you instruct the agent to delete your files, it may well try.
- The daemon's HTTP API asking no password from programs on the same computer.
  That is documented and deliberate — see below.

**Genuinely interesting, please report:**

- **Getting around the permission gateway.** A tool of any agent that acts without
  it, a call that does something other than the question said, or an agent changing
  what is in `~/.yuyutsava/access/`. How it works:
  [ADR-007](docs/architecture/decisions/ADR-007-permission-gateway.md).
- **Sandbox escape.** A sandboxed command that reads or changes anything outside its
  project, deletes in it without permission, reaches a website or a local server
  nobody allowed, or gets another program to do so. On a Mac, on Linux or in Docker.
- **Indirect prompt injection with real consequence** — content in a file, web
  page or tool result that causes the agent to take a privileged action the
  user did not ask for and would not have approved. This is the most valuable
  category and the least explored.
- **A yes that covers too much.** Saving more than the question showed, or a saved
  answer counting for something else.
- **Credential leakage.** API keys reaching logs, traces, artifacts, the
  transcript store, or a model prompt they were not meant to reach.
- **MCP boundary problems.** A scoped-out MCP server's tools reaching an agent
  that should not see them.
- **Reaching the daemon.** Another computer without `YUYUTSAVA_API_TOKEN`, or a web
  page in the user's browser, getting an answer from it.

---

## Operational notes

**The daemon binds loopback and is auth-exempt there.** Binding it to any other
interface requires `YUYUTSAVA_API_TOKEN`. Do not expose the daemon to a network
you do not trust; it is not hardened for that, and the API can drive an agent
with filesystem and shell access.

**Commands run in a sandbox** on a Mac, on Linux with bubblewrap, and in Docker.
Without one, every command asks and runs with your rights. `yuyutsava permissions` says
which you have. An MCP server's own program is not in a sandbox: its calls ask, but it
runs as you.

**Keys live in `~/.yuyutsava/secrets.toml` and `settings.toml`,** readable by you alone and
by no agent. A checkout can also have a `.env`, which is gitignored. If you fork or publish
a branch, check you have not committed one.

**Run history is real data.** Checkpoint and transcript stores hold your actual
prompts and model output. `.langgraph_api/` in particular is gitignored for
exactly this reason — it has been committed by accident before. Do not commit
it, and scrub logs before pasting them into an issue.
