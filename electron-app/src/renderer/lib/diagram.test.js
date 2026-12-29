import { describe, expect, it } from 'vitest'
import { PAIRS } from '../theme/pairs'
import { askToFix, DIAGRAM_MIME, drawDiagram, isDiagram } from './diagram'

const [night, day] = PAIRS
const drawn = async (source, pair = night) => {
  const drawing = await drawDiagram(source, pair)
  return { ...drawing, svg: decodeURIComponent(drawing.url.split(',').slice(1).join(',')) }
}

// Every kind an agent is told it can ask for.
const KINDS = {
  flowchart: 'flowchart TD\n  A[Start] --> B{Busy?}\n  B -->|yes| C["ask()"]',
  sequence: 'sequenceDiagram\n  You->>App: Hello\n  App-->>You: Hi',
  class: 'classDiagram\n  Desk <|-- Rescue',
  state: 'stateDiagram-v2\n  [*] --> Running',
  er: 'erDiagram\n  CHAT ||--o{ MESSAGE : has',
  mindmap: 'mindmap\n  root((Trip))\n    Food',
  gantt: 'gantt\n  dateFormat YYYY-MM-DD\n  section Trip\n  Pack :a1, 2026-12-01, 2d',
  pie: 'pie\n  "Food" : 40\n  "Travel" : 60',
}

describe('drawDiagram', () => {
  it.each(Object.entries(KINDS))('draws a %s as an image with a size', async (_, source) => {
    const { svg, width, height } = await drawn(source)
    expect(svg).toMatch(/^<svg /)
    expect(svg).toContain(`width="${width}" height="${height}"`)
    expect(width).toBeGreaterThan(0)
    expect(height).toBeGreaterThan(0)
  })

  it('keeps the words, in any script', async () => {
    const { svg } = await drawn('flowchart LR\n  A[नमस्ते] --> B[Hello]')
    expect(svg).toContain('नमस्ते')
    expect(svg).toContain('Hello')
  })

  it("uses the window's two colours", async () => {
    const dark = await drawn(KINDS.flowchart, night)
    const light = await drawn(KINDS.flowchart, day)
    expect(dark.svg).toContain('#333333')
    expect(light.svg).toContain('#cccccc')
    expect(light.svg).not.toContain('#333333')
  })

  it('takes nothing from a link or a tag in the source', async () => {
    const { svg } = await drawn(
      'flowchart LR\n  A["<img src=x onerror=alert(1)>"] --> B\n  click B "javascript:alert(1)"',
    )
    expect(svg).not.toContain('<img')
    expect(svg).not.toContain('javascript:')
  })

  it('says which line is wrong', async () => {
    const wrong = drawDiagram('flowchart TD\n  A[Start --> B{Oops', night)
    await expect(wrong).rejects.toMatchObject({ line: 2 })
  })

  it('refuses what is not a diagram', async () => {
    await expect(drawDiagram('just some words', night)).rejects.toThrow()
  })
})

describe('askToFix', () => {
  it('names the diagram and gives the reason', async () => {
    const problem = await drawDiagram('flowchart TD\n  A[Start --> B', night).catch((e) => e)
    const text = askToFix('How it starts', problem)
    expect(text).toContain('"How it starts"')
    expect(text).toContain('line 2')
  })
})

describe('isDiagram', () => {
  it('is told by the type of the file, not the kind of thing', () => {
    expect(isDiagram({ kind: 'diagram', mime: DIAGRAM_MIME })).toBe(true)
    expect(isDiagram({ kind: 'diagram', mime: 'image/png' })).toBe(false)
    expect(isDiagram(null)).toBe(false)
  })
})
