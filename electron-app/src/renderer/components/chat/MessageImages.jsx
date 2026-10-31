import React, { useState } from 'react'
import { visualUrl } from '../../api/client'
import '../artifacts/inline.css'
import Lightbox from '../artifacts/Lightbox'
import VisualActions from '../artifacts/VisualActions'

// Inline rendering of a message's rendered artifacts (charts/diagrams/tables/…)
// right inside the chat/voice bubble — Claude-Desktop style. Click to zoom.
// `images` is the message's `images` array from useConverse.
export default function MessageImages({ images }) {
  const [zoomed, setZoomed] = useState(null)
  // Deleting an inline artifact removes it from disk/DB; hide it here too so the
  // bubble doesn't keep a now-broken <img> around.
  const [hidden, setHidden] = useState(() => new Set())
  const onDeleted = (id) => setHidden((cur) => new Set(cur).add(id))
  if (!images || images.length === 0) return null
  const shown = images.filter((img) => !hidden.has(img.visual_id))
  if (shown.length === 0) return null

  return (
    <div className="msg-art-list">
      {shown.map((img) => (
        <figure key={img.visual_id} className="msg-art">
          <img
            data-zoom
            src={visualUrl(img.url)}
            alt={img.title || img.kind}
            loading="lazy"
            onClick={() => setZoomed(img)}
          />
          <figcaption>
            <span>{img.title || img.kind}</span>
            <VisualActions visual={img} onDeleted={onDeleted} />
          </figcaption>
        </figure>
      ))}
      <Lightbox v={zoomed} onClose={() => setZoomed(null)} onDeleted={onDeleted} />
    </div>
  )
}
