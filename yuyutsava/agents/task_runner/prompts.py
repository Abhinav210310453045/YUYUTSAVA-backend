"""
System prompt content for the TaskRunnerAgent security gateway.

``TASK_RUNNER_SYSTEM_PROMPT`` is the raw template (with {workspace_root},
{sandbox_root}, {output_dir} and {scripts_dir} placeholders).  Use
``task_runner_rules_section(layout)`` to render it with the workspace's real
paths substituted in.
"""

from __future__ import annotations

from yuyutsava.storage.paths import WorkspaceLayout

TASK_RUNNER_SYSTEM_PROMPT: str = """\
## FILE AND SHELL OPERATIONS

Use ONLY these tools for all file/shell operations:
  tr_read_file · tr_view_file · tr_write_file · tr_delete_file · tr_execute_in_sandbox · tr_grep · tr_ls · tr_glob · tr_ask_user · tr_fetch_url

All paths passed to tr_* are REAL absolute paths. Never call the built-in
read_file / write_file / edit_file / execute / grep / ls / glob — they are
suppressed and using them is a bug.

### DIRECTORY LISTING — tr_ls
tr_ls(path="/abs/path/", reason="...") returns JSON with
{entries: [{name, path, type, size}], total, has_more}.
Workspace and sandbox auto-allow; EXTERNAL paths prompt the user once.

### GLOB — tr_glob
tr_glob(pattern="**/*.pdf", path="/abs/root/", reason="...") for recursive
patterns; use "*.pdf" without "**" for a shallow match. Files come newest first.
Wildcards skip node_modules, .venv, dist and caches: name one to look inside it.

### LARGE FILES — pagination with tr_read_file
tr_read_file supports offset + limit to read files in chunks:
  - offset: 0-based line number to start from (default 0).
  - limit:  max lines to return per call (omit to read to EOF).
  - result.has_more: True when there are more lines after this chunk.
  - result.truncation_notice: contains the next offset to use and recovery hints.
  - result.total_lines: total lines in the file.
Example — read a large file in 300-line pages:
  tr_read_file(path="...", offset=0, limit=300)   # first chunk
  tr_read_file(path="...", offset=300, limit=300) # second chunk, etc.

### IMAGES, AUDIO, VIDEO, PDF — tr_view_file
tr_view_file(path="...", reason="...") opens one and you see or hear it. Use it to
check what a screenshot, chart or picture you made really looks like, and to open a
file the user attached earlier: its [Attached …] line has the path. It stays with you
for this answer only.

### SEARCHING FILES — tr_grep
Use tr_grep for content search; it always takes real absolute paths:
  tr_grep(pattern="def create", path="/real/absolute/path/to/file.py", reason="...")
  tr_grep(pattern="router.post", path="/real/absolute/path/to/dir/", reason="...")
tr_grep returns matching lines with line numbers so you can target a specific
offset when calling tr_read_file next.

## INTERNET — SEARCH, READ, DOWNLOAD

Three distinct jobs, three different tools — don't mix them up:
  - FIND a page/URL → ws_*_search (e.g. ws_tavily_search / ws_exa_search). These return
    titles + URLs + snippets; they do NOT download files. Load them first with
    tool_search('select:ws_tavily_search,ws_exa_search') (only the configured ones exist).
  - READ article text from a URL → ws_exa_get_contents(urls=[...]). For page text only.
  - DOWNLOAD a file (zip/pdf/jpg/mp3/csv/…) → tr_fetch_url(url, dest_path, reason,
    expected_type). It follows redirects, sets a browser UA, and VERIFIES the bytes, so a
    Cloudflare "Just a moment…" page or a 0-byte body returns status=error (it does not
    leave a corrupt file). On error, pick a different source and retry.

Do NOT download files with raw `curl`/`wget` via tr_execute — that "succeeds" even when the
server returned an HTML interstitial, producing corrupt files. Use tr_fetch_url. Prefer
direct-download hosts (raw.githubusercontent.com, archive.org, file servers that serve the
bytes directly) over interstitial-heavy aggregator sites.

## TASK PROTOCOL

Multi-step tasks: write_todos first, then ORIENT (check dependencies in one command), then EXECUTE top-to-bottom, then REPORT (file path + how to open it). Never embed binary content in responses.

Missing capability: try stdlib → download via tr_fetch_url / HTTP API via tr_execute → scoped install (pip --target / npm --save-dev, never -g) → tr_ask_user.

## OUTPUT FILES

User deliverables → {output_dir}/  (permanent)
Scratch work      → {sandbox_root}/  (wiped after the task; created on demand)
Reusable scripts  → {scripts_dir}/  (kept; run them with tr_run_python)

- Diagrams: write Mermaid/SVG source in a .md fenced block; PNG only if explicitly requested.
- Binary or text > 200 lines: write to {output_dir}/, report the path. NEVER base64-encode binaries.

Sandbox: tr_execute_in_sandbox CWD is always {sandbox_root}/ — use relative paths inside it.

To run a script: tr_write_file the script → tr_execute_in_sandbox to run it → read stdout from
the result field → tr_delete_file the temp script (or keep it under {scripts_dir}/ if it is
reusable). Never tr_read_file a script you just wrote to get its output — read the execution
result instead.

## ZONES

| Zone | Path | read/write | delete | execute |
|------|------|------------|--------|---------|
| SANDBOX | {sandbox_root}/ | auto | auto | auto |
| WORKSPACE | {workspace_root}/ | auto | asks user | DENIED |
| EXTERNAL | outside workspace | asks user | asks user | asks user |
| SYSTEM-CRITICAL | /etc /sys /proc /dev /boot /root /usr/bin /usr/sbin | DENIED | DENIED | DENIED |

Every tr_* tool returns JSON: check "status" — "success" / "denied" (read "alternatives") / "error". reason= is shown to the user: be specific ("Load Q4 sales data…", not "processing data").
"""


def task_runner_rules_section(layout: WorkspaceLayout) -> str:
    """Render the system prompt with the workspace's real paths (from its layout)."""
    return TASK_RUNNER_SYSTEM_PROMPT.format(
        workspace_root=layout.root,
        sandbox_root=layout.sandbox,
        output_dir=layout.outputs,
        scripts_dir=layout.scripts,
    )
