import React, { useState, useRef, useCallback } from 'react'
import { ArrowsOut, CaretRight, DotsThree, Plus } from '@phosphor-icons/react'
import { deleteTodoAttachment } from '../../api/client'
import { humanAge } from './shared'
import { resolveBlock } from './artifactBlocks'
import ResizeHandle from '../common/ResizeHandle'
import { Confirm, Menu, Tile, useMenu } from '../ui'
import { clamp, startResize } from '../../lib/resize'

// The card's attachment gallery as a bottom drawer — a slim always-visible
// bar that rises to a resizable panel (VS Code terminal style). Tiles carry
// an "on: <objective>" tag when the upload was dropped onto an objective
// (a meta snapshot, so it survives objective deletion).

const ATT_H_KEY = 'yy.todo.attH'
const ATT_MIN = 180

// Kinds whose preview is a static render — clicking it opens the big view.
const CLICK_TO_EXPAND = new Set(['image', 'diagram'])

function AttachmentTile({ attachment, cardId, onDeleted, onExpand }) {
  const [asking, setAsking] = useState(false)
  const menu = useMenu()
  const Block = resolveBlock(attachment)
  const clickable = CLICK_TO_EXPAND.has(attachment.kind)
  const onObjective = attachment.meta?.objective_title

  const remove = async () => {
    await deleteTodoAttachment(cardId, attachment.attachment_id)
    onDeleted?.(attachment.attachment_id)
  }

  const items = [
    { id: 'open', label: 'Open large', letter: 'O', onPick: () => onExpand?.(attachment) },
    { id: 'delete', label: 'Delete', letter: 'D', danger: true, onPick: () => setAsking(true) },
  ]

  return (
    <div className="todo-file" onContextMenu={menu.open}>
      <div className="todo-file__head">
        <span title={onObjective ? `Attached to ${onObjective}` : undefined}>
          <b>{attachment.title || attachment.kind}</b>
          {onObjective ? `, on ${onObjective}` : ''}, {humanAge(attachment.created_ts)}
        </span>
        <Tile
          variant="quiet"
          size="s"
          square
          aria-label="Open large"
          onClick={() => onExpand?.(attachment)}
        >
          <ArrowsOut aria-hidden />
        </Tile>
        <Tile variant="quiet" size="s" square aria-label="More for this file" onClick={menu.open}>
          <DotsThree weight="bold" aria-hidden />
        </Tile>
      </div>
      <div
        onClick={clickable ? () => onExpand?.(attachment) : undefined}
        style={{ minWidth: 0, cursor: clickable ? 'zoom-in' : 'default' }}
      >
        <Block attachment={attachment} cardId={cardId} />
      </div>
      <Menu at={menu.at} onClose={menu.close} items={items} label="Actions for this file" />
      <Confirm
        open={asking}
        title="Delete this file for good?"
        detail="It goes from this TODO. Your downloads stay."
        onConfirm={remove}
        onClose={() => setAsking(false)}
      />
    </div>
  )
}

export default function AttachmentsDrawer({
  cardId,
  attachments,
  open,
  onToggle,
  uploading = 0,
  onFiles,
  onDeleted,
  onExpand,
}) {
  // Drawer height (open state) — default ~40% of the window, persisted.
  const [height, setHeight] = useState(() => {
    const v = Number(localStorage.getItem(ATT_H_KEY))
    const max = Math.round(window.innerHeight * 0.6)
    return v >= ATT_MIN && v <= max ? v : Math.round(window.innerHeight * 0.4)
  })
  const [hDragging, setHDragging] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const fileInputRef = useRef(null)

  const startHDrag = useCallback(
    (e) =>
      startResize(e, {
        axis: 'y',
        sizeAt: (dy) => clamp(height - dy, ATT_MIN, Math.round(window.innerHeight * 0.6)),
        onSize: setHeight,
        onStart: () => setHDragging(true),
        onEnd: (h) => {
          setHDragging(false)
          localStorage.setItem(ATT_H_KEY, String(h))
        },
      }),
    [height],
  )

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        flexShrink: 0,
        borderTop: '1px solid var(--line)',
      }}
    >
      {open && <ResizeHandle onMouseDown={startHDrag} side="top" />}

      {/* The always-visible bar — the drawer's toggle and drop hint. */}
      <div
        onClick={() => onToggle(!open)}
        onDragOver={(e) => {
          e.preventDefault()
          setDragOver(true)
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragOver(false)
          if (e.dataTransfer?.files?.length) onFiles(e.dataTransfer.files, {})
        }}
        className="todo-files__bar"
        data-over={dragOver}
      >
        <span>
          <CaretRight aria-hidden style={{ transform: open ? 'rotate(90deg)' : 'none' }} />
          Files
          {attachments.length > 0 && <span className="num">{attachments.length}</span>}
        </span>
        {uploading > 0 && <span>Uploading</span>}
        <span className="todo-files__hint">Drop files anywhere. Drop on a step to link them.</span>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          style={{ display: 'none' }}
          onChange={(e) => {
            onFiles(e.target.files, {})
            e.target.value = ''
          }}
        />
        <Tile
          size="s"
          disabled={uploading > 0}
          onClick={(e) => {
            e.stopPropagation()
            fileInputRef.current?.click()
          }}
        >
          <Plus aria-hidden />
          Upload
        </Tile>
      </div>

      {/* The gallery panel. */}
      {open && (
        <div
          onDragOver={(e) => {
            e.preventDefault()
            setDragOver(true)
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragOver(false)
            if (e.dataTransfer?.files?.length) onFiles(e.dataTransfer.files, {})
          }}
          style={{
            height,
            overflowY: 'auto',
            padding: 14,
            background: dragOver ? 'var(--surface-1)' : 'transparent',
            transition: hDragging ? 'none' : 'height 0.15s ease',
          }}
        >
          {attachments.length === 0 ? (
            <p className="todo-hint">Drop files here, upload one, or ask Tinker for a diagram.</p>
          ) : (
            <div className="todo-files__grid">
              {attachments.map((a) => (
                <AttachmentTile
                  key={a.attachment_id}
                  attachment={a}
                  cardId={cardId}
                  onDeleted={onDeleted}
                  onExpand={onExpand}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
