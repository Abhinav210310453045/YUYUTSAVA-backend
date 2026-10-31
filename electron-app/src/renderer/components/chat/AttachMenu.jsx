import React, { useCallback, useState } from 'react'
import { File, Plus } from '@phosphor-icons/react'
import { Popover, Tile } from '../ui'

// Adding to a message. The chat can only carry text so far, so attaching files
// says so rather than offering something that would fail. When the backend can
// take them, `onPick` is the seam and this item stops being disabled.
export default function AttachMenu({ onPick = null }) {
  const [open, setOpen] = useState(false)
  const close = useCallback(() => setOpen(false), [])
  return (
    <span className="ui-anchor">
      <Tile
        variant="quiet"
        size="s"
        square
        aria-label="Add to this message"
        onClick={() => setOpen((o) => !o)}
      >
        <Plus aria-hidden />
      </Tile>
      <Popover open={open} onClose={close}>
        <button type="button" className="ui-opt" disabled={!onPick} onClick={onPick}>
          <File aria-hidden />
          Attach a file
          <em>Coming soon</em>
        </button>
      </Popover>
    </span>
  )
}
