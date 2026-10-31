import React, { useState } from 'react'
import { CaretRight } from '@phosphor-icons/react'
import {
  hasWord,
  toolFailed,
  toolInput,
  toolOutcome,
  toolOutput,
  toolTarget,
  toolWord,
} from '../../conversations/toolView'
import { Tile } from '../ui'
import './toolBlock.css'

function Part({ label, children }) {
  if (!children) return null
  return (
    <div className="tool__part">
      <b>{label}</b>
      <pre className="selectable">{children}</pre>
    </div>
  )
}

function stateOf(tool, live) {
  if (tool.done) return toolFailed(tool.name, tool.out, tool.failed) ? 'failed' : 'done'
  return live ? 'running' : 'stopped'
}

// One step of the agent's work, one line until someone wants more. Open, it shows
// why the agent did it, what the tool was given and what came back. A step that
// goes on after its tool returns, a background task, gives its own `status` and
// shows `children` in place of the output.
export default function ToolBlock({ tool, live, onOpenTasks, status = null, children = null }) {
  const [open, setOpen] = useState(false)
  const state = status?.state || stateOf(tool, live)
  const outcome =
    status?.word ||
    (state === 'stopped' ? 'Stopped' : toolOutcome(tool.name, tool.out, tool.failed))
  const background = toolWord(tool.name) === 'BACKGROUND'
  return (
    <div className="tool" data-state={state} data-open={open} data-word={hasWord(tool.name)}>
      <button
        type="button"
        className="tool__row"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="tool__word">{toolWord(tool.name)}</span>
        <span className="tool__target">{toolTarget(tool.name, tool.args)}</span>
        <span className="tool__outcome">
          {state === 'running' && <i aria-label="Running" />}
          {(state !== 'running' || status) && outcome}
          {state === 'failed' && <i className="ui-hazard" aria-hidden />}
        </span>
        <CaretRight aria-hidden />
      </button>
      {open && (
        <div className="tool__body">
          <Part label="WHY">{tool.args?.reason}</Part>
          <Part label="IN">{toolInput(tool.name, tool.args)}</Part>
          {children || <Part label="OUT">{tool.done ? toolOutput(tool.out) : tool.words}</Part>}
          {background && onOpenTasks && (
            <Tile size="s" onClick={onOpenTasks}>
              Open in Tasks
            </Tile>
          )}
        </div>
      )}
    </div>
  )
}
