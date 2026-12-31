import React, { useState } from 'react'
import { Segmented, Tile } from '../ui'
import { coversOf, replyFor, toolGroups } from './permission'

// One thing about to happen. A command or a file's text keeps its lines and is
// never cut: what is hidden is what would have been worth reading.
function Line({ label, text, block }) {
  return (
    <div className="ask-line" data-block={!!block}>
      <span>{label}</span>
      {block ? <pre className="selectable">{text}</pre> : <p className="selectable">{text}</p>}
    </div>
  )
}

function ToolPicker({ tools, picked, onPick }) {
  const toggle = (name) =>
    onPick(picked.includes(name) ? picked.filter((n) => n !== name) : [...picked, name])
  return (
    <ul className="ask-tools">
      {tools.map((tool) => (
        <li key={tool.name}>
          <label>
            <input
              type="checkbox"
              checked={picked.includes(tool.name)}
              onChange={() => toggle(tool.name)}
            />
            {tool.name}
            {tool.deletes && <small>can delete</small>}
            {tool.read_only && !tool.deletes && <small>only reads</small>}
          </label>
        </li>
      ))}
    </ul>
  )
}

export default function PermissionAsk({ ask, answering, onAnswer }) {
  const iv = ask.interrupt_value
  const groups = toolGroups(iv)
  const [group, setGroup] = useState('one')
  const [picked, setPicked] = useState([])
  const tools = group === 'some' ? picked : groups.find((g) => g.value === group)?.tools || []
  const covers = tools.length ? `use ${tools.length} of its tools` : coversOf(iv)

  return (
    <>
      <div className="ask-lines">
        {iv.lines.map((line, i) => (
          <Line key={i} {...line} />
        ))}
      </div>
      {iv.reason && (
        <p className="selectable ask-card__why">
          <span>The agent says:</span> {iv.reason}
        </p>
      )}
      {groups.length > 1 && (
        <Segmented
          label="What to allow besides this"
          options={groups}
          value={group}
          onChange={setGroup}
        />
      )}
      {group === 'some' && (
        <ToolPicker tools={iv.server_tools} picked={picked} onPick={setPicked} />
      )}
      <div className="ask-card__options">
        {iv.choices.map((choice) => (
          <Tile
            key={choice.answer}
            size="s"
            variant={choice.answer === 'approve' ? 'primary' : 'tile'}
            disabled={answering}
            onClick={() => !answering && onAnswer?.(ask, replyFor(choice.answer, tools))}
          >
            {choice.label}
          </Tile>
        ))}
      </div>
      {covers && (
        <p className="ask-card__covers">Allowing it for more than once means: {covers}.</p>
      )}
    </>
  )
}
