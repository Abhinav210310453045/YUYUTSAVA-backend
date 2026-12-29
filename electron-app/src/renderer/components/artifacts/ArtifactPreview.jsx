import React, { useEffect, useRef, useState } from 'react'
import { File, Link, Play } from '@phosphor-icons/react'
import { fetchText, visualUrl } from '../../api/client'
import { isDiagram } from '../../lib/diagram'
import SandboxBlock from '../todos/artifactBlocks/SandboxBlock'
import { blockSrc } from '../todos/artifactBlocks/src'
import { isSheet } from './feed'
import Picture from './Picture'
import { useLiveSlot, useSeen } from './usePreviewVisible'

const EXCERPT_CHARS = 220
const SHEET_ROWS = 6

function PagePreview({ item }) {
  const ref = useRef(null)
  const live = useLiveSlot(ref)
  return (
    <div className="art__page" ref={ref}>
      {live ? (
        <SandboxBlock attachment={item.record} cardId={item.cardId} preview />
      ) : (
        <h3>{item.title}</h3>
      )}
    </div>
  )
}

function Sheet({ text }) {
  const rows = text.trim().split('\n').slice(0, SHEET_ROWS)
  return (
    <table className="art__sheet">
      <tbody>
        {rows.map((row, i) => (
          <tr key={i}>
            {row.split(',').map((cell, j) => (
              <td key={j}>{cell}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// A document shows its opening words, large, the way a page of a book would. A
// sheet shows its first rows.
function DocumentPreview({ item }) {
  const ref = useRef(null)
  const seen = useSeen(ref)
  const [text, setText] = useState('')
  const src = blockSrc(item.record, item.cardId)

  useEffect(() => {
    if (!seen) return undefined
    let stale = false
    fetchText(src)
      .then((body) => {
        if (!stale) setText(body)
      })
      .catch(() => {})
    return () => {
      stale = true
    }
  }, [seen, src])

  return (
    <div ref={ref} style={{ height: '100%' }}>
      {text && isSheet(item.record) ? (
        <Sheet text={text} />
      ) : (
        <div className="art__excerpt">
          {text.replace(/^[#>\s*-]+/gm, '').slice(0, EXCERPT_CHARS) || item.title}
        </div>
      )}
    </div>
  )
}

function ImagePreview({ item }) {
  const src = item.visual ? visualUrl(item.record.url) : blockSrc(item.record, item.cardId)
  return (
    <Picture
      className="art__image"
      data-fit={item.visual || isDiagram(item.record) ? 'contain' : 'cover'}
      record={item.record}
      src={src}
      title=""
      small
      loading="lazy"
    />
  )
}

// A shape for the sound, the same each time for the same clip. Not a real waveform.
function bars(id) {
  const seed = [...id].reduce((sum, char) => sum + char.charCodeAt(0), 0)
  return Array.from({ length: 64 }, (_, i) => 18 + 76 * Math.abs(Math.sin((i + seed) * 0.61)))
}

function SoundPreview({ item }) {
  return (
    <div className="art__sound">
      <Play aria-hidden weight="fill" />
      <div className="art__wave" aria-hidden>
        {bars(item.id).map((height, i) => (
          <i key={i} style={{ height: `${height}%` }} />
        ))}
      </div>
    </div>
  )
}

function FilePreview({ item }) {
  const Icon = item.type === 'link' ? Link : File
  return (
    <div className="art__file">
      <Icon aria-hidden />
    </div>
  )
}

const PREVIEWS = {
  page: PagePreview,
  document: DocumentPreview,
  image: ImagePreview,
  sound: SoundPreview,
}

export default function ArtifactPreview({ item }) {
  const Preview = PREVIEWS[item.type] || FilePreview
  return <Preview item={item} />
}
