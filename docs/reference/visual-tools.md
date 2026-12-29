# Visual Wings — the `yuyutsava/visuals` library

Give the agent the ability to **show**, not just tell: charts, diagrams, styled
tables, syntax-highlighted code, math, and timelines — without paying for an
image-generation model.

The core (`yuyutsava/visuals/`) is a **delivery-agnostic** library: the same
renderers are reused as LLM tools, a REST endpoint, and an SSE event. The CLI
sees the file path, and a diagram's source; the app shows the picture in the chat,
in Voice and on the Artifacts page.

---

## What each underlying tool/library does

| Tool / Library | Family | Input | Output | Runs where | Offline? | Notes |
|---|---|---|---|---|---|---|
| **matplotlib** | Data charts | data (arrays/JSON) | PNG | in-process | ✅ | bar, line, pie, scatter, histogram, box. Also powers tables & math. |
| **seaborn** | Statistical charts | tabular data | PNG (matplotlib) | in-process | ✅ | heatmap, violin, correlation. |
| **matplotlib table** | Styled tables | rows + columns | PNG | in-process | ✅ | Native table (no browser needed, unlike a pandas `.style` HTML export). |
| **Pygments** | Code-to-image | source + language | PNG | in-process | ✅ | Syntax-highlighted snapshot. Needs Pillow. |
| **matplotlib mathtext** | Math / LaTeX | LaTeX string | PNG | in-process | ✅ | Equations without a LaTeX install. |
| **Pillow** | Image utils | image bytes | image bytes | in-process | ✅ | Pulled in by Pygments' image formatter. |
| **Mermaid** | Diagram-as-code | mermaid script | its source (`.mmd`) | the app | ✅ | flowchart, sequence, ER, mindmap, gantt, class. Drawn where it is shown, in your colours. |
| **Graphviz (DOT)** | Graph diagrams | DOT text | PNG | local `dot` **or** Kroki | ✅ | Dependency graphs, trees, networks. Local `dot` used when installed. |
| **PlantUML** | UML | PlantUML text | PNG | Kroki | ✅ (self-host) | Full UML coverage. |
| **D2** | Modern diagrams | D2 text | PNG | Kroki | ✅ (self-host) | Nicer aesthetics than Mermaid. |
| **Kroki** | Unified diagram API | any of the above | PNG/SVG | one HTTP service | ✅ (self-host) | Single endpoint renders Graphviz/PlantUML/D2 + ~20 more. |

**Design decision:** charts / tables / code / math render **in-process** (pure
Python, always offline). A diagram is written in **Mermaid**, which nothing has to be
installed or started for: `vis_diagram` saves the source, and the app draws it with the
Mermaid library it carries. The other languages are for people who ask for them:
Graphviz uses a local `dot`, and **Kroki** covers PlantUML, D2 and ~20 more.

---

## Installation

```bash
uv pip install -e ".[visuals]"     # matplotlib, seaborn, pandas, pygments, pillow
```

### When a diagram has a mistake

Only drawing a diagram shows whether its source is right. If it isn't, the app says
what is wrong, shows the source, and offers **Ask to fix it**, which sends the reason
back to the agent. The terminal always shows the source and where the file is.

### Diagram service (Kroki)

Only needed for diagrams in PlantUML or D2, and for Graphviz without a local `dot`.
Self-host with one container:

```bash
docker run -d --name kroki -p 8000:8000 yuzutech/kroki
```

Config via env (defaults to `http://localhost:8000`):

```bash
export YUYUTSAVA_KROKI_URL=http://localhost:8000   # or https://kroki.io (sends source out)
```

If none is reachable, `vis_diagram` says so and the agent offers Mermaid instead.
Everything else keeps working.

---

## Using it

### 1. As agent tools (`vis_*`)

Discovered through the normal lazy tool catalog (`tool_search`). Available to the
master **and** background sub-agents. Each returns JSON with a disk `path` (for
the CLI/user) and a `url` (for the UI):

| Tool | Purpose |
|---|---|
| `vis_chart` | data → bar/line/pie/scatter/histogram/heatmap |
| `vis_diagram` | Mermaid source → diagram (graphviz/plantuml/d2 when asked for) |
| `vis_table` | rows + columns → styled table image |
| `vis_code` | source code → syntax-highlighted image |
| `vis_math` | LaTeX → equation image |
| `vis_timeline` | dated/numbered items → timeline / Gantt |

### 2. As a REST API

```bash
curl -XPOST localhost:7654/visuals/render -H 'Content-Type: application/json' -d '{
  "kind": "chart",
  "spec": {"chart_type": "bar", "title": "Sales",
           "labels": ["Q1","Q2","Q3"],
           "series": [{"name": "2026", "data": [4,6,5]}]}
}'
# -> {"visual_id": "vis_…", "kind": "chart", "url": "/visuals/vis_…", ...}
curl localhost:7654/visuals/vis_… -o chart.png
```

List a session's visuals (Artifacts panel): `GET /sessions/{id}/visuals`.

### 3. Over SSE / WebSocket

When a `vis_*` tool runs in a converse turn, the daemon emits an `image`
StreamEvent on `/ws/converse` alongside the normal `tool_result`:

```json
{"type": "image", "visual_id": "vis_…", "url": "/visuals/vis_…",
 "kind": "chart", "title": "Sales", "mime": "image/png", "path": "/…/vis_….png"}
```

A Mermaid diagram has `"mime": "text/vnd.mermaid"`, and its `url` serves the source.

### 4. Directly in Python (library, no agent)

```python
from yuyutsava.visuals import render
result = render("math", {"latex": "E = mc^2"})
open("out.png", "wb").write(result.image_bytes)
```

---

## Spec reference

- **chart** — `chart_type` (bar|barh|line|pie|scatter|histogram|heatmap; `barh`
  = horizontal bars, best for long category names), `title`,
  `x_label`, `y_label`; `labels` + `series:[{name,data}]` (bar/line/scatter);
  `values`+`labels` (pie); `values`+`bins` (histogram); `matrix`+`row_labels`+`col_labels` (heatmap).
- **diagram** — `language`, `source`, `title`.
- **table** — `columns:[…]`, `rows:[[…]]`, `title`, `highlight:{row,col}`.
- **code** — `source`, `language`, `title`.
- **math** — `latex` (no surrounding `$`), `title`.
- **timeline** — `title`, `items:[{label,start,end,status}]` (start/end are ISO
  dates or numbers; status ∈ done|active|todo|blocked).

## Storage & retention

PNGs and Mermaid sources (`.mmd`) are written to `.yuyutsava/outputs/visuals/` in the workspace (so the CLI can point at
them) and indexed in the `visual_artifacts` table in `state.db`. They are
session-scoped user output: removed when the session is deleted (`purge_session`),
not aged out by the TTL sweeper.
