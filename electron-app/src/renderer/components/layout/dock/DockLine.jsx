import React, { useState } from 'react'
import { Check, Copy } from '@phosphor-icons/react'

const ALERT = new Set(['WARNING', 'ERROR', 'CRITICAL'])
const TAGS = { DEBUG: 'DBG', INFO: 'INF', WARNING: 'WRN', ERROR: 'ERR', CRITICAL: 'CRT' }
const PREFIX = { tool_call: '→ ', tool_result: '← ', http_log: 'HTTP ' }

function clock(ts) {
  return new Date(ts * 1000).toTimeString().slice(0, 8)
}

// `yuyutsava.context.compaction` → `context.compaction`: the prefix is on every line.
const shortLogger = (name) => String(name || '').replace(/^yuyutsava\./, '')

export default function DockLine({ line }) {
  const [copied, setCopied] = useState(false)
  const copy = () => {
    try {
      const raw = line.raw ?? { kind: line.kind, text: line.text, ts: line.ts }
      navigator.clipboard.writeText(JSON.stringify(raw, null, 2))
      setCopied(true)
      setTimeout(() => setCopied(false), 1000)
    } catch {
      // A payload that can't be serialised just isn't copied.
    }
  }
  const CopyIcon = copied ? Check : Copy
  const classes = ['dock__line']
  if (!line.level) classes.push('dock__line--plain')
  if (ALERT.has(line.level)) classes.push('dock__line--alert')
  return (
    <div className={classes.join(' ')}>
      <time>{clock(line.ts || Date.now() / 1000)}</time>
      {line.level && <span title={line.level}>{TAGS[line.level] || line.level}</span>}
      {line.level && <span title={line.logger}>{shortLogger(line.logger)}</span>}
      <em>
        {PREFIX[line.kind] || ''}
        {line.text}
      </em>
      <button type="button" onClick={copy} title="Copy the raw event" aria-label="Copy">
        <CopyIcon aria-hidden />
      </button>
    </div>
  )
}
