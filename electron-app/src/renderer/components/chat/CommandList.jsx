import React, { useEffect, useRef } from 'react'
import { Tile } from '../ui'
import './commandList.css'

// What `/` offers. Focus stays in the box, so typing goes on narrowing the list: the
// mouse presses are stopped before they can take it.
function CommandList({ list, index, onPick }) {
  const current = useRef(null)

  useEffect(() => {
    current.current?.scrollIntoView({ block: 'nearest' })
  }, [index])

  return (
    <div className="cmd-list" role="listbox" aria-label="Commands">
      {list.map((item, i) => (
        <button
          key={item.value}
          ref={i === index ? current : null}
          type="button"
          role="option"
          aria-selected={i === index}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => onPick(item)}
        >
          <b>
            {item.value}
            {item.usage && <em> {item.usage}</em>}
          </b>
          <span>{item.about}</span>
        </button>
      ))}
    </div>
  )
}

// What a command had to say, or that a word was not a command.
function CommandNote({ note, onSend, onClose }) {
  return (
    <div className="cmd-note">
      <span>{note.text}</span>
      {note.unknown && (
        <Tile size="s" onClick={() => onSend(note.unknown)}>
          Send as a message
        </Tile>
      )}
      <Tile variant="quiet" size="s" onClick={onClose}>
        OK
      </Tile>
    </div>
  )
}

// Everything `/` puts above the chat box.
export default function CommandPopups({ commands, onSend }) {
  const { list, index, note, pick, clearNote } = commands
  return (
    <>
      {list.length > 0 && <CommandList list={list} index={index} onPick={pick} />}
      {note && <CommandNote note={note} onSend={onSend} onClose={clearNote} />}
    </>
  )
}
