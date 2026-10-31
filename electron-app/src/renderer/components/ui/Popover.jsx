import React, { useEffect, useRef } from 'react'

// Floats beside its trigger. Put both in a `.ui-anchor`: a click anywhere else
// closes it, and a click on the trigger is left for the trigger to handle.
export default function Popover({ open, onClose, side = 'top', align = 'left', children }) {
  const ref = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => {
      if (!ref.current?.parentElement?.contains(e.target)) onClose?.()
    }
    const onKey = (e) => {
      if (e.key === 'Escape') onClose?.()
    }
    window.addEventListener('mousedown', onDown)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('mousedown', onDown)
      window.removeEventListener('keydown', onKey)
    }
  }, [open, onClose])

  if (!open) return null
  return (
    <div ref={ref} className={`ui-pop ui-pop--${side} ui-pop--${align}`}>
      {children}
    </div>
  )
}
