# TaskRunner: the tools that touch the computer

Every file, command and download of every agent goes through the `tr_*` tools of one
`TaskRunnerAgent` (`agents/task_runner/agent.py`). It has no opinion about what is allowed:
that is the permission gateway's job, for these tools and all others. The reasons are in
[ADR-007](decisions/ADR-007-permission-gateway.md); what a user sees is in the
[permissions guide](../guides/permissions.md).

## One call

```mermaid
sequenceDiagram
    participant M as Model
    participant P as GatewayPolicy
    participant G as Gateway
    participant U as User
    participant T as tr_* tool
    participant S as Sandbox or executor
    M->>P: tool call
    P->>G: authorize_call(name, arguments)
    G->>G: describe → facts → never / rules / zones
    opt something needs an answer
        G->>U: one question (LangGraph interrupt)
        U-->>G: once, chat, project or no
    end
    G-->>P: Permit or Refusal
    P->>T: runs only with a Permit
    T->>T: follow the path again, must match the permit
    T->>S: do exactly that
    S-->>M: JSON: status, result, error
```

## The parts

| Module | What it does |
|---|---|
| `agents/task_runner/tools/` | The tools, grouped by what they touch. `bind_tools(agent)` makes them |
| `agents/task_runner/dispatch.py` | From an allowed operation to the code that does it, using the permit's paths and command |
| `agents/task_runner/executor.py` | The file, search and download work, and commands outside the sandbox |
| `permissions/describe.py` | What each tool will touch, from its arguments |
| `permissions/zones.py`, `zones.json` | Places and their rules; links followed, the strictest wins |
| `permissions/rules.py` | One saved permission, and what it covers |
| `permissions/store.py` | The files in `~/.yuyutsava/access/`, their seals and the log |
| `permissions/question.py` | The question, its choices and what each saves |
| `permissions/gateway.py` | The decision |
| `permissions/mcp_claims.py` | What each connected MCP server says about its tools |
| `policy/builtin/permission.py` | The glue: in front of every tool of every agent |
| `sandbox/` | Where commands run: `spec.py` what one may touch, `run.py` which kind there is, then `seatbelt.py`, `bubblewrap.py` with `inside.py`, `docker.py`; `proxy.py` the way to allowed websites |

## The tools

| Tool | Asks |
|---|---|
| `tr_read_file` `tr_view_file` `tr_ls` `tr_glob` `tr_grep` | Outside the project, and for private files |
| `tr_write_file` | The same, and for files that run later |
| `tr_delete_file` | Everywhere but the scratch folder |
| `tr_execute_in_sandbox` `tr_run_python` | For `delete=`, `hosts=` and private or outside files in `read=` |
| `tr_execute` | Always. Outside the sandbox, with the user's rights |
| `tr_command_output` `tr_command_stop` | Never: they read or stop a command of this chat, which was decided about when it started |
| `tr_command_input` | Every time for a command outside the sandbox, whatever was allowed before. Never in it |
| `tr_fetch_url` | For the website, and for where it is saved |
| `tr_request_access` | Asks for several of these at once, before they are needed |
| `tr_ask_user` `tr_sysinfo` | Never |

## Adding a tool

1. Write it so that it does nothing without `current_permit(...)`, or hands an
   `OperationRequest` to `agent.handle`.
2. Add a describer in `permissions/describe.py`. A tool with nothing to decide about goes in
   `HARMLESS`, with the reason.
3. `test/permissions/test_every_tool_is_described.py` fails until one of the two is done.
