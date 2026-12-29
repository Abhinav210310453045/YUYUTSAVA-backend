import React, { useContext } from 'react'
import { useDiagram } from '../../hooks/useDiagram'
import { askToFix, isDiagram } from '../../lib/diagram'
import { AskAgent } from '../chat/askAgent'
import { Tile } from '../ui'
import './picture.css'

// The source, with the line that stopped it marked.
function Source({ source, line }) {
  return (
    <pre className="diagram__source">
      {source.split('\n').map((text, i) => (
        <span key={i} data-wrong={i + 1 === line}>
          {text || ' '}
        </span>
      ))}
    </pre>
  )
}

function CannotDraw({ title, source, problem }) {
  const ask = useContext(AskAgent)
  const where = problem.line && source.split('\n').length > 1 ? ` on line ${problem.line}` : ''
  return (
    <div className="diagram" onClick={(e) => e.stopPropagation()}>
      <p>This diagram has a mistake{where}, so it can’t be drawn.</p>
      <Source source={source} line={problem.line} />
      {ask && (
        <Tile size="s" onClick={() => ask(askToFix(title, problem))}>
          Ask to fix it
        </Tile>
      )}
    </div>
  )
}

function Diagram({ src, title, small, ...img }) {
  const { drawing, source, problem, gone } = useDiagram(src)
  if (drawing) return <img {...img} data-diagram src={drawing.url} alt={title} />
  if (gone) return <p className="diagram">This diagram could not be opened.</p>
  if (!problem) return <div className="diagram__wait" aria-busy="true" />
  // No room to explain on a thumbnail. Opening it does.
  if (small) return <Source source={source} line={problem.line} />
  return <CannotDraw title={title} source={source} problem={problem} />
}

// A picture an agent made, wherever it is shown. `small` is a thumbnail that opens;
// everything else goes to the <img>.
export default function Picture({ record, src, title, small = false, ...img }) {
  if (isDiagram(record)) return <Diagram src={src} title={title} small={small} {...img} />
  return <img {...img} src={src} alt={title} />
}
