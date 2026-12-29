---
name: YUYUTSAVA
description: An AI agent that runs on your computer, in two colours and keycap tiles.
colors:
  ground: "#000000"
  ink: "#ffffff"
  ambience-top: "#000000"
  ambience-dock: "#060606"
  ambience-side: "#0a0a0a"
  ambience-canvas: "#121212"
  ambience-float: "#1f1f1f"
  surface-1: "#1a1a1a"
  surface-2: "#242424"
  surface-3: "#333333"
  text-2: "#bdbdbd"
  text-3: "#999999"
  tile-face: "#303030"
  tile-lip: "#0f0f0f"
  tile-edge: "#525252"
typography:
  page-title:
    fontFamily: "Schibsted Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "2.1em"
    fontWeight: 800
    lineHeight: 1.1
    letterSpacing: "-0.028em"
  greeting:
    fontFamily: "Schibsted Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontWeight: 800
    letterSpacing: "-0.03em"
  section:
    fontFamily: "Schibsted Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.14em"
    fontWeight: 750
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Schibsted Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 450
    lineHeight: 1.5
  label:
    fontFamily: "Schibsted Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.9em"
    fontWeight: 650
  code:
    fontFamily: "JetBrains Mono, ui-monospace, SF Mono, Menlo, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.6
rounded:
  row: "8px"
  tile: "9px"
  panel: "11px"
  tile-large: "11px"
  card: "14px"
  dialog: "18px"
components:
  button-tile:
    backgroundColor: "{colors.tile-face}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.tile}"
    height: "38px"
    padding: "0 14px 4px"
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.ground}"
    typography: "{typography.label}"
    rounded: "{rounded.tile}"
    height: "38px"
    padding: "0 14px 4px"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.text-2}"
    rounded: "{rounded.tile}"
  input:
    backgroundColor: "{colors.surface-1}"
    textColor: "{colors.ink}"
    rounded: "{rounded.tile}"
    height: "36px"
    padding: "0 11px"
  dialog:
    backgroundColor: "{colors.ambience-float}"
    textColor: "{colors.ink}"
    rounded: "{rounded.dialog}"
  artifact-tile:
    backgroundColor: "{colors.surface-1}"
    rounded: "{rounded.card}"
---

# Design System: YUYUTSAVA

## Overview

**Creative North Star: The Two-Colour Workbench.** A dark room with one kind of light in it. Everything on screen is made from two colours and the distance between them, so hierarchy comes from lightness, weight and space, not from hue. The buttons are physical: keycaps you press.

It replaces a neon developer tool, and it serves two people at once. Someone with no technical background has to understand every screen. Someone technical can always reach the detail, one click away, in a popup or a disclosure. There is one interface, not two modes.

Colours above are the default pair, Night. They are resolved examples only: the real values are derived.

## Colors

A theme is exactly two colours, `ground` and `ink`, chosen in Settings. Six pairs ship (Night, Day, Graphite, Paper, Midnight, Forest), and a person can pick their own. A pair below 4.5:1 is refused.

- **Everything is mixed.** Every surface and text tier is `color-mix(in srgb, var(--ink) N%, var(--ground))`. Light pairs use their own percentages under `[data-scheme='light']`.
- **Mix in srgb, not oklab.** `ink 7%` then means what it says. In oklab, lightness is perceptual and the same 7% lands almost on black.
- **Ambience is a ladder.** Bars are darker than the sheet they frame: top bar, then dock, then sidebar, then canvas, with popups lightest. In a light pair the ladder inverts: the bars darken and the canvas is the ground itself.
- **There is no third colour.** Failure reads through words, an icon and the hatched hazard marker. `--danger` defaults to ink, so a real red later is a one-line change.
- **A screen never names a colour.** `scripts/check-colour-literals.js` fails the lint on a literal, and `theme/tokens.test.js` fails on a token nothing defines. `colour-ok: <why>` exempts a line, with a reason. Diagrams on a white canvas are content, and use this.
- **Rendered images can't follow the pair,** so charts and tables use neutral greys, with series told apart by large jumps in lightness.

## Typography

Schibsted Grotesk Variable for everything a person reads, self-hosted because the content security policy blocks remote fonts. JetBrains Mono for code and logs only.

Titles are heavy and tightly tracked. The owner's brief is white bold words, so headings go to 800 and past the usual caution. Body is 15px at 450. Sizes are in `em` and `rem`, so Settings → Text size reaches every screen. Nothing is uppercase with wide tracking.

Schibsted's tabular figures widen the comma and full stop (`$1 , 850`), so `.num` goes on bare numbers only.

## Layout

The shell is a grid: top bar, sidebar, canvas, bottom dock. The canvas is a sheet with a rounded top-left corner. Under 1100px the sidebar collapses to a 60px rail (or with ⌘B). The dock is a status strip that opens to a resizable panel (⌘J), capped at 40% of the window. The app's minimum size is 900×600.

Every list page uses `PageShell`: a large title, one line on what is here, actions on the right, then sections 40px apart with sticky headers. Rows are hairlines and space, never a stack of tiles. Settings puts a tab column beside a pane, and each setting is a label column beside its controls.

A diagram an agent draws takes the pair: its boxes, lines and words are steps between ground and ink, redrawn when the pair changes. In the big view it sits on a card of its own, so nothing shows through. One that can't be drawn says which line is wrong, shows its text with that line marked, and offers "Ask to fix it" where there is a chat to ask.

Artifacts is a 12-column mosaic with 118px rows, packed densely, where tile size follows the kind of thing. A column layout falls to 6 and 12 columns under 760px.

## Elevation & Depth

Flat, layered by tone. Depth is lightness on the ambience ladder, and popups are the only layer with a shadow. Keycap tiles carry inset shadows, which are their edge and lip, not elevation. The canvas's soft top light sits on `.canvas::after`, above the content, or a sticky header's band would show.

## Shapes

Straight sides and small radii: 8–9px on controls, 11px on panels, 14px on artifact tiles, 18px on dialogs. Circles are for the mic alone. There are no pill buttons.

## Components

**Keycap tile.** Every button. Straight sides, with the lower third falling into a heavier bottom lip made by an inset shadow. The gradient must stop well short of the lip colour, or the lip has no edge and the tile just looks shorter. Pressing moves it down 2px and compresses the lip to 1px, in 90ms. Variants are `tile`, `primary` (one per view) and `quiet` (lip on hover, for dense rows). Sizes are 32, 38 and 46.

**Tool block.** One row per tool the agent uses, between its words, in the order it happened: an uppercase word in `--mono`, what it acted on, how it went. A click opens WHY, IN and OUT. YUYUTSAVA's own tools get a word from `toolWords.json`; an MCP tool keeps its original name. Runs longer than 5 keep the latest on show. A background task's block follows the task and opens into its words, tools and result.

**Steps block.** The agent's list of steps for a turn: one row saying what it is on and how far along it is, `STEPS  Edit the artifact  8 of 9`, opening to a checklist. One per turn, updated where it first appeared, and never folded away. "Plan" stays free for Plan mode.

**Thinking line.** One quiet line where a model thought, above what it said: `Thinking… 6s · ≈110 tokens` while it thinks, then `Thought for 22s · 1,240 tokens`. A click opens the text. `≈` always marks an estimate. Never `tabular-nums`: this font widens a comma in a number.

**Ask card.** One card for every question and permission, in Chat, the Inbox, Tasks and the overlay. In a chat it floats above the box as a popup, and hiding it is not an answer. Who is asking, the question, then keycap answers. Full detail sits behind Details. Consent choices keep every scope.

**Model card.** What the ask card becomes when a model doesn't answer. The title says what happened to which model, the text says it in the provider's words where only it knows why, and the first tile is the model that works. Choosing to wait shrinks it to one line with a countdown, and the way out stays on it. Anywhere a model is picked, a second line says how it has done lately.

**Tasks popup.** The same dialog from two doors: the top bar opens it on all chats, a chip in the chat box on that chat.

**Menu.** What can be done to one thing, on a right-click or on dots that show on hover. It sits on the page, so nothing clips it, and only the list it opened from closes it by scrolling, because a chat scrolls itself while a reply streams. Each row has a letter key. A two-colour theme has no red, so a line above Delete sets it apart. Anything that can't be undone then asks: a small popup with the thing's name, what goes with it, and Keep or Delete.

**Glide.** The one signature motion: on first send, the chat box glides from centre to bottom through the View Transitions API. Everything else is short feedback, and all of it stops under reduced motion.

## Do's and Don'ts

Do:

- Derive every colour from `ground` and `ink`.
- Write for someone new: "Background service", never "daemon". "Step", never "objective". On screen it is TODOs, and Tasks means background tasks.
- Keep technical detail, one click away.
- Say what happened and what to do next when something fails.

Don't:

- Add a third colour, a glow or neon.
- Use an AI-star logo anywhere. The model control shows the model's name.
- Stack same-sized tiles to make a list.
- Use glyphs or emoji as icons. Icons are Phosphor Bold.
- Show raw ids, tool names or file paths by default. Tool words are the one uppercase label: the owner asked for READ, WEBSEARCH and the rest.
- Show JSON, anywhere. Structured data goes through `conversations/readable.js`.
- Use a thick coloured border down one side of a card.
