import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

const WIDTH = 200
const EDGE = 8

// Where a menu opens, and whether it is open. `open` takes the click or right-click
// that asked for it: a right-click opens at the pointer, a button under itself.
export function useMenu() {
  const [at, setAt] = useState(null)
  const open = useCallback((e) => {
    e.preventDefault()
    e.stopPropagation()
    const from = e.currentTarget
    const box = e.type === 'contextmenu' ? null : from.getBoundingClientRect()
    setAt(box ? { x: box.left, y: box.bottom + 4, from } : { x: e.clientX, y: e.clientY, from })
  }, [])
  const close = useCallback(() => setAt(null), [])
  return { at, open, close }
}

// A short list of actions on one thing. It sits on the page itself, because the
// lists it opens from scroll and clip. `items`: [{ id, label, letter, danger, onPick
// }]; a letter is a key that picks the item while the menu is open.
export default function Menu({ at, onClose, items, label }) {
  const ref = useRef(null)

  useEffect(() => {
    if (!at) return undefined
    ref.current?.querySelector('button')?.focus()
    const away = (e) => {
      if (!ref.current?.contains(e.target)) onClose()
    }
    // Only the list it opened from: a chat scrolls itself for as long as a reply streams.
    const scrolled = (e) => {
      if (e.target.contains(at.from)) onClose()
    }
    window.addEventListener('mousedown', away, true)
    window.addEventListener('scroll', scrolled, true)
    return () => {
      window.removeEventListener('mousedown', away, true)
      window.removeEventListener('scroll', scrolled, true)
    }
  }, [at, onClose])

  if (!at) return null

  const pick = (item) => {
    onClose()
    item.onPick()
  }

  const onKeyDown = (e) => {
    const buttons = [...ref.current.querySelectorAll('button')]
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    const letter = items.find((item) => item.letter?.toLowerCase() === e.key.toLowerCase())
    if (e.key === 'Escape') onClose()
    else if (step) {
      const from = buttons.indexOf(document.activeElement)
      buttons[(from + step + buttons.length) % buttons.length].focus()
    } else if (letter) pick(letter)
    else return
    e.preventDefault()
    e.stopPropagation()
  }

  return createPortal(
    <div
      ref={ref}
      className="ui-menu"
      role="menu"
      aria-label={label}
      onKeyDown={onKeyDown}
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => {
        e.preventDefault()
        e.stopPropagation()
      }}
      style={{
        left: Math.min(at.x, window.innerWidth - WIDTH - EDGE),
        top: Math.min(at.y, window.innerHeight - items.length * 36 - EDGE),
        width: WIDTH,
      }}
    >
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          role="menuitem"
          data-danger={!!item.danger}
          onClick={() => pick(item)}
        >
          <span>{item.label}</span>
          {item.letter && <kbd>{item.letter}</kbd>}
        </button>
      ))}
    </div>,
    document.body,
  )
}
