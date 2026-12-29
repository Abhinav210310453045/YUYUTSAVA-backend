"""Diagram-as-code renderer.

Mermaid needs nothing: its source is what is saved, and the app draws it with the
Mermaid library it carries. Graphviz is drawn by the local ``dot`` when there is
one. PlantUML, D2 and the rest go to a Kroki service, which has to be set up.

Spec shape::

    {"language": "mermaid" | "graphviz" | "plantuml" | "d2" | ...,
     "source": str, "title": str | None}
"""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Any

from ._kroki import render_via_kroki
from .types import MERMAID_MIME, RenderResult, VisualError

# Common aliases → canonical Kroki language ids.
_ALIASES = {
    "dot": "graphviz",
    "gv": "graphviz",
    "puml": "plantuml",
    "uml": "plantuml",
    "mmd": "mermaid",
    "flowchart": "mermaid",
    "sequence": "mermaid",
}


#: Source pasted with the fence it had in a Markdown document.
_FENCED = re.compile(r"\A\s*```[^\n]*\n(.*?)\n?```\s*\Z", re.DOTALL)


def render_diagram(spec: dict[str, Any]) -> RenderResult:
    language = str(spec.get("language", "")).lower().strip()
    language = _ALIASES.get(language, language)
    source = _unfenced(str(spec.get("source") or ""))
    if not language:
        raise VisualError("diagram requires a 'language' (e.g. mermaid, graphviz, plantuml, d2)")
    if not source:
        raise VisualError("diagram requires 'source'")

    mime = "image/png"
    if language == "mermaid":
        data, mime = source.encode("utf-8"), MERMAID_MIME
    elif language == "graphviz":
        data = _render_graphviz(source)
    else:
        data = render_via_kroki(language, source)

    return RenderResult(
        image_bytes=data,
        mime=mime,
        kind="diagram",
        title=spec.get("title") or "Diagram",
        width=None,
        height=None,
        source=source,
    )


def _unfenced(source: str) -> str:
    fenced = _FENCED.match(source)
    return (fenced.group(1) if fenced else source).strip()


def _render_graphviz(source: str) -> bytes:
    """Prefer the local ``dot`` binary; fall back to Kroki if it is absent."""
    dot = shutil.which("dot")
    if not dot:
        return render_via_kroki("graphviz", source)
    try:
        proc = subprocess.run(
            [dot, "-Tpng"],
            input=source.encode("utf-8"),
            capture_output=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VisualError(f"local graphviz render failed: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace")[:300].strip()
        raise VisualError(f"graphviz rejected the DOT source: {detail}")
    return proc.stdout
