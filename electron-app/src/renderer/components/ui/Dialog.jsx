import React, { useEffect, useRef } from 'react'
import { X } from '@phosphor-icons/react'
import Tile from './Tile'

// A popup's title bar. `children` sit beside the title.
export function DialogHead({ title, onClose, children }) {
  return (
    <div className="ui-dialog__head">
      <h2>{title}</h2>
      {children}
      <Tile variant="quiet" size="s" square onClick={onClose} aria-label="Close">
        <X aria-hidden />
      </Tile>
    </div>
  )
}

// A popup over the whole window, on the platform's own <dialog>: it traps focus and
// closes on Esc. Focus lands on the dialog itself, so opening with the mouse doesn't
// put a focus ring on its first control.
export default function Dialog({ open, onClose, label, className = '', children }) {
  const ref = useRef(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) {
      dialog.showModal()
      dialog.focus()
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [open])

  return (
    <dialog
      ref={ref}
      className={`ui-dialog ${className}`.trim()}
      aria-label={label}
      tabIndex={-1}
      onCancel={(e) => {
        e.preventDefault()
        onClose?.()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.()
      }}
    >
      {open && children}
    </dialog>
  )
}
