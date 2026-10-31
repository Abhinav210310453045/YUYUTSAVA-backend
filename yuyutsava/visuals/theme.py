"""Shared black-and-white palette for every rendered visual.

An image can't follow the app's colour pair, so it uses neutrals that sit on any
of them. Renderers call :func:`apply_matplotlib` once per figure; the diagram/code
backends read the hex values directly.
"""

from __future__ import annotations

# Core palette (hex) — kept in one place so charts, tables, code and math agree.
BG_DEEP = "#0b0b0b"
BG_CARD = "#141414"
GRID = "#303030"
TEXT = "#f2f2f2"
TEXT_MUTED = "#a3a3a3"
HIGHLIGHT = "#2c2c2c"

# Used in order for multi-series charts. With no hue to tell series apart, each
# step jumps in lightness, so neighbours in a legend stay distinct.
ACCENTS = [
    "#ffffff",
    "#7a7a7a",
    "#c8c8c8",
    "#555555",
    "#a0a0a0",
    "#e4e4e4",
]

# Pygments style name for code-to-image (dark, ships with pygments).
CODE_STYLE = "monokai"
# Kroki theme hint for Mermaid diagrams.
MERMAID_THEME = "dark"


def apply_matplotlib(fig, ax_list) -> None:
    """Paint a matplotlib figure + axes with the dark theme in-place."""
    fig.patch.set_facecolor(BG_DEEP)
    for ax in ax_list:
        ax.set_facecolor(BG_CARD)
        ax.tick_params(colors=TEXT_MUTED, labelsize=9)
        for spine in ax.spines.values():
            spine.set_color(GRID)
        ax.title.set_color(TEXT)
        ax.xaxis.label.set_color(TEXT_MUTED)
        ax.yaxis.label.set_color(TEXT_MUTED)
        ax.grid(True, color=GRID, linewidth=0.5, alpha=0.6)
        ax.set_axisbelow(True)  # white bars would show the grid through them
