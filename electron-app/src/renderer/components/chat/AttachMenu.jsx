import React, { useCallback, useRef, useState } from 'react'
import { File, Plus } from '@phosphor-icons/react'
import { Popover, Tile } from '../ui'

const KINDS = 'image/*,audio/*,video/*,application/pdf,.heic,.heif'

// Adding files to a message. `onPick` gets the files chosen.
export default function AttachMenu({ onPick }) {
  const [open, setOpen] = useState(false)
  const picker = useRef(null)
  const close = useCallback(() => setOpen(false), [])
  const picked = (e) => {
    onPick([...e.target.files])
    e.target.value = '' // so the same file can be chosen again
  }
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
      <input ref={picker} type="file" multiple hidden accept={KINDS} onChange={picked} />
      <Popover open={open} onClose={close}>
        <button
          type="button"
          className="ui-opt"
          onClick={() => {
            close()
            picker.current.click()
          }}
        >
          <File aria-hidden />
          Attach files
        </button>
        <div className="ui-pop__hint">
          Images, audio, video and PDFs. You can also paste them or drop them on the chat.
        </div>
      </Popover>
    </span>
  )
}
