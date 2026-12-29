import { mix, schemeOf } from '../theme/pairs'

// A Mermaid diagram arrives as its source and is drawn here, in the window's two
// colours, so it needs no service and nothing is sent out. It is shown as an image:
// text an agent wrote never becomes part of the page.
export const DIAGRAM_MIME = 'text/vnd.mermaid'
export const isDiagram = (record) => record?.mime === DIAGRAM_MIME

// The amount of ink in each slice, neighbours far enough apart to tell which is which.
const SLICES = [0.36, 0.14, 0.27, 0.08, 0.32, 0.18, 0.4, 0.11, 0.24, 0.16, 0.34, 0.2]

function coloursOf({ ground, ink }) {
  const at = (amount) => mix(ink, ground, amount)
  const each = (name, from) =>
    Object.fromEntries(SLICES.map((amount, i) => [`${name}${i + from}`, at(amount)]))
  return {
    darkMode: schemeOf(ground) === 'dark',
    background: at(0.1),
    primaryColor: at(0.2),
    primaryTextColor: ink,
    primaryBorderColor: at(0.5),
    secondaryColor: at(0.14),
    tertiaryColor: at(0.08),
    lineColor: at(0.7),
    textColor: ink,
    clusterBkg: at(0.05),
    clusterBorder: at(0.3),
    edgeLabelBackground: at(0.1),
    noteBkgColor: at(0.26),
    noteTextColor: ink,
    noteBorderColor: at(0.4),
    pieSectionTextColor: ink,
    pieOpacity: '1',
    ...each('pie', 1),
  }
}

// What the source says, drawn. Throws a DiagramError when it can't be.
export async function drawDiagram(source, pair) {
  // Loaded with the first diagram: most chats have none.
  const { default: mermaid } = await import('mermaid')
  try {
    const config = { theme: 'base', themeVariables: coloursOf(pair) }
    const { svg, width, height } = await mermaid.render('diagram', source, { config })
    // An image has no container to fill, so it needs a size of its own.
    const sized = svg.replace('width="100%"', `width="${width}" height="${height}"`)
    return { url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(sized)}`, width, height }
  } catch (error) {
    throw new DiagramError(error)
  }
}

// Why it can't be drawn, in a sentence, and the `line` that stopped it when one did.
export class DiagramError extends Error {
  constructor({ message, shortMessage = message, line = null }) {
    super(shortMessage)
    this.line = line
  }
}

// To the agent that made it, in the person's name.
export function askToFix(title, { message, line }) {
  const where = line ? ` on line ${line}` : ''
  return `The diagram "${title}" has a mistake${where}, so it can't be drawn. Please fix it and show it again.\n\n${message}`
}

const SHARPNESS = 2
// Past this, a canvas comes back empty.
const MAX_SIDE = 8000

// The diagram as a picture file, on the colour it is shown on.
export async function diagramPng(source, pair) {
  const { url, width, height } = await drawDiagram(source, pair)
  const image = new Image()
  image.src = url
  await image.decode()
  const scale = Math.min(SHARPNESS, MAX_SIDE / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(width * scale)
  canvas.height = Math.round(height * scale)
  const context = canvas.getContext('2d')
  context.fillStyle = mix(pair.ink, pair.ground, 0.1)
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(image, 0, 0, canvas.width, canvas.height)
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'))
}
