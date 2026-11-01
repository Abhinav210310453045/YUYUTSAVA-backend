import React, { useState } from 'react'
import { DotsThree, PushPin } from '@phosphor-icons/react'
import { deleteSession, updateSession } from '../../api/client'
import { Confirm, Menu, useMenu } from '../ui'

function liveState(session, liveThreads) {
  if (session.needs_you) return { kind: 'asks', label: 'Waiting for your answer' }
  if (session.running) return { kind: 'working', label: 'Working' }
  if (liveThreads.has(session.thread_id)) return { kind: 'task', label: 'Background task running' }
  return null
}

// One chat in the side panel. Right-click it, or use the dots that show on hover:
// rename it, pin it to the top, or delete it for good. *onChanged* reloads the list.
export default function ChatRow({ session, activeId, liveThreads, onOpen, onChanged, onDeleted }) {
  const { at, open, close } = useMenu()
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const live = liveState(session, liveThreads)

  async function change(changes) {
    await updateSession(session.id, changes)
    onChanged()
  }

  function finishRenaming(e) {
    const title = e.target.value.trim()
    setRenaming(false)
    if (title && title !== session.title) change({ title })
  }

  async function remove() {
    await deleteSession(session.id)
    onDeleted(session)
  }

  const items = [
    { id: 'rename', label: 'Rename', letter: 'R', onPick: () => setRenaming(true) },
    {
      id: 'pin',
      label: session.pinned ? 'Unpin' : 'Pin',
      letter: 'P',
      onPick: () => change({ pinned: !session.pinned }),
    },
    { id: 'delete', label: 'Delete', letter: 'D', danger: true, onPick: () => setDeleting(true) },
  ]

  if (renaming) {
    return (
      <input
        className="sidebar__rename"
        aria-label="Name of this chat"
        defaultValue={session.title}
        autoFocus
        onFocus={(e) => e.target.select()}
        onBlur={finishRenaming}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.target.blur()
          if (e.key === 'Escape') setRenaming(false)
        }}
      />
    )
  }

  return (
    <>
      <div className="sidebar__chat" data-menu={!!at} onContextMenu={open}>
        <button
          type="button"
          className="sidebar__row"
          aria-current={session.thread_id === activeId ? 'page' : null}
          onClick={() => onOpen(session)}
        >
          {session.pinned && <PushPin className="sidebar__pin" weight="fill" aria-label="Pinned" />}
          <span>{session.title}</span>
          {live && (
            <i
              className={`sidebar__live sidebar__live--${live.kind}`}
              title={live.label}
              aria-label={live.label}
            />
          )}
        </button>
        <button
          type="button"
          className="sidebar__more"
          aria-label={`More for ${session.title}`}
          onClick={open}
        >
          <DotsThree weight="bold" aria-hidden />
        </button>
      </div>
      <Menu at={at} onClose={close} items={items} label={`Actions for ${session.title}`} />
      <Confirm
        open={deleting}
        title="Delete this chat for good?"
        detail={
          session.running
            ? 'It is still working. This stops it, and removes everything in it.'
            : 'This removes everything in it, and it cannot be undone.'
        }
        onConfirm={remove}
        onClose={() => setDeleting(false)}
      />
    </>
  )
}
