#!/usr/bin/env python
"""Every Mermaid diagram in the docs actually renders.

A broken one is easy to miss. The Markdown is valid, the fence is balanced, the
file looks right in an editor, and the diagram simply is not there. For example,
``AskUser: HITL without interrupt()`` in a mindmap: ``word(...)`` is *node-shape*
syntax there, so empty parens are a parse error. Only rendering can see it.

Draws each block with the Mermaid library the app carries, so it needs Node and
``npm install`` in ``electron-app/`` and nothing else. Skips when either is missing,
so it never blocks a commit, but says so rather than reporting success.

Run:  .venv/bin/python scripts/verify_diagrams.py
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "electron-app"

#: Reads ``[source, …]`` on stdin; answers ``["" or what is wrong with it, …]``.
_DRAW = """
import mermaid from 'mermaid'
let input = ''
for await (const chunk of process.stdin) input += chunk
const found = []
for (const [i, source] of JSON.parse(input).entries()) {
  try { await mermaid.render(`d${i}`, source); found.push('') }
  catch (error) { found.push(error.message) }
}
console.log(JSON.stringify(found))
"""


def _blocks(text: str) -> list[tuple[int, str]]:
    """``(line number of the opening fence, source)`` for each mermaid block."""
    out: list[tuple[int, str]] = []
    for m in re.finditer(r"```mermaid\n(.*?)```", text, flags=re.S):
        out.append((text[: m.start()].count("\n") + 1, m.group(1)))
    return out


def _problems(sources: list[str]) -> list[str]:
    """What is wrong with each of *sources*; empty for one that draws."""
    drawn = subprocess.run(
        ["node", "--input-type=module", "-e", _DRAW],
        input=json.dumps(sources),
        capture_output=True,
        text=True,
        cwd=APP,
        check=True,
        timeout=120,
    )
    return json.loads(drawn.stdout)


def main() -> int:
    if not shutil.which("node") or not (APP / "node_modules" / "mermaid").is_dir():
        print("SKIP — this needs Node, and `npm install` in electron-app/.")
        print("       (diagrams NOT verified — this is a skip, not a pass)")
        return 0

    failures = 0
    for path in sorted((ROOT / "docs").rglob("*.md")):
        blocks = _blocks(path.read_text(encoding="utf-8"))
        if not blocks:
            continue
        problems = _problems([source for _, source in blocks])
        bad = [
            f"    block {index} (line {line_no}): {' '.join(problem.split())[:200]}"
            for index, ((line_no, _), problem) in enumerate(zip(blocks, problems), 1)
            if problem
        ]
        status = "OK" if not bad else f"{len(bad)} BROKEN"
        print(f"{path.relative_to(ROOT)!s:<48} {len(blocks):>2} diagrams  {status}")
        print("".join(f"{line}\n" for line in bad), end="")
        failures += len(bad)

    print()
    if failures:
        print(f"{failures} diagram(s) will not render. Fix before committing.")
        return 1
    print("All diagrams render.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
