import React, { useEffect, useState } from 'react'

export default function CountdownBadge({ expiresTs }) {
  const [secs, setSecs] = useState(() => Math.max(0, Math.round(expiresTs - Date.now() / 1000)))

  useEffect(() => {
    const id = setInterval(() => {
      setSecs(Math.max(0, Math.round(expiresTs - Date.now() / 1000)))
    }, 1000)
    return () => clearInterval(id)
  }, [expiresTs])

  const mm = String(Math.floor(secs / 60)).padStart(2, '0')
  const ss = String(secs % 60).padStart(2, '0')

  return (
    <span className="num" style={secs < 60 ? { color: 'var(--danger)', fontWeight: 700 } : null}>
      {mm}:{ss}
    </span>
  )
}
