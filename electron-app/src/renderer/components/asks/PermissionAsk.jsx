import React, { useState } from 'react'
import { Segmented, Tile } from '../ui'
import { askedTool, coversOf, itemsOf, replyFor, tickedFirst, toolGroups } from './permission'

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

// Things to tick: a server's tools, or what an agent asks for ahead of time.
function Picker({ choices, picked, fixed, onPick }) {
  const toggle = (id) =>
    onPick(picked.includes(id) ? picked.filter((n) => n !== id) : [...picked, id])
  return (
    <ul className="ask-tools">
      {choices.map((choice) => (
        <li key={choice.id}>
          <label>
            <input
              type="checkbox"
              checked={choice.id === fixed || picked.includes(choice.id)}
              disabled={choice.id === fixed}
              onChange={() => toggle(choice.id)}
            />
            {choice.label}
            {choice.note && <small>{choice.note}</small>}
          </label>
        </li>
      ))}
    </ul>
  )
}

const toolChoice = (tool) => ({
  id: tool.name,
  label: tool.name,
  note: tool.deletes ? 'can delete' : tool.read_only ? 'only reads' : '',
})

export default function PermissionAsk({ ask, answering, onAnswer }) {
  const iv = ask.interrupt_value
  const groups = toolGroups(iv)
  const [group, setGroup] = useState('one')
  const items = itemsOf(iv)
  const [picked, setPicked] = useState(() => tickedFirst(iv))
  const tools = group === 'some' ? picked : groups.find((g) => g.value === group)?.tools || []
  const pick = items.length ? picked : tools
  const covers = tools.length ? `use ${tools.length} of its tools` : coversOf(iv)

  return (
    <>
      <div className="ask-lines">
        {iv.lines
          .filter((line) => !items.some((item) => item.id === line.label))
          .map((line, i) => (
            <Line key={i} {...line} />
          ))}
      </div>
      {items.length > 0 && (
        <Picker
          choices={items.map((i) => ({ id: i.id, label: i.says, note: i.warning }))}
          picked={picked}
          onPick={setPicked}
        />
      )}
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
        <Picker
          choices={iv.server_tools.map(toolChoice)}
          picked={picked}
          fixed={askedTool(iv)}
          onPick={setPicked}
        />
      )}
      <div className="ask-card__options">
        {iv.choices.map((choice) => (
          <Tile
            key={choice.answer}
            size="s"
            variant={choice.answer === 'approve' ? 'primary' : 'tile'}
            disabled={answering || (items.length > 0 && !pick.length && choice.answer !== 'reject')}
            onClick={() => !answering && onAnswer?.(ask, replyFor(choice.answer, pick))}
          >
            {choice.label}
          </Tile>
        ))}
      </div>
      {covers && !items.length && (
        <p className="ask-card__covers">Allowing it for more than once means: {covers}.</p>
      )}
    </>
  )
}
