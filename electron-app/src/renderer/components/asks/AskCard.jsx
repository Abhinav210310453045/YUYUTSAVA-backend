import React, { useState } from 'react'
import { CaretRight } from '@phosphor-icons/react'
import { agoFrom } from '../../lib/time'
import { Tile } from '../ui'
import AskQuestions from './AskQuestions'
import { askerOf, askSummary, askTitle, isQuestion, optionWords, prettyBody } from './askWords'
import './askCard.css'

// The one ask card. Inline in the owning chat, in the Inbox, and in the
// always-on-top overlay — all three render this, so an ask looks and behaves
// identically wherever you happen to answer it.
//
// Collapsed: who is asking, a one-line summary, the options.
// Expanded: the full command, every path, the reason, risk and zone, the session
// it belongs to and the agent path. That detail comes from the structured
// `interrupt_value`, which the wire record now carries — without it a card can
// only ever show a truncated summary, which is not enough to judge a
// permission request by.

function DetailRow({ label, children }) {
  if (children == null || children === '') return null
  return (
    <>
      <dt>{label}</dt>
      <dd className="selectable">{children}</dd>
    </>
  )
}

function Details({ ask, who }) {
  const iv = ask.interrupt_value || {}
  const paths = Array.isArray(iv.paths) ? iv.paths : iv.paths ? [iv.paths] : []
  const scope = [iv.zone && `zone: ${iv.zone}`, iv.risk_level && `risk: ${iv.risk_level}`]
  return (
    <dl className="ask-card__details">
      {ask.body !== iv.command && <DetailRow label="What">{prettyBody(ask.body)}</DetailRow>}
      <DetailRow label="Command">{iv.command}</DetailRow>
      <DetailRow label="Paths">{paths.join('\n')}</DetailRow>
      <DetailRow label="Reason">{iv.reason}</DetailRow>
      <DetailRow label="Scope">{scope.filter(Boolean).join(', ')}</DetailRow>
      <DetailRow label="Chat">{ask.thread_id || ask.session_id}</DetailRow>
      <DetailRow label="TODO">{ask.card_id}</DetailRow>
      <DetailRow label="Task">{ask.task_id}</DetailRow>
      <DetailRow label="Agent">{ask.agent_path || who}</DetailRow>
    </dl>
  )
}

export default function AskCard({
  ask,
  onAnswer, // (ask, response) => Promise<boolean>
  answering = false,
  // Compact chrome for the overlay, where vertical space is scarce.
  dense = false,
  // The large version: the Inbox's question of the moment.
  featured = false,
  // Rendered top-right — the overlay's X (hide without answering).
  headerAction = null,
  defaultExpanded = false,
  // `1 of 2`, when others are waiting behind this one.
  count = '',
}) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  if (!ask) return null

  const iv = ask.interrupt_value || {}
  const options = ask.options || []
  // Anything with no choices is answered in words, whoever raised it.
  const question = isQuestion(ask) || options.length === 0
  const who = askerOf(ask)
  const age = agoFrom(ask.created_ts)
  const summary = askSummary(ask)
  const high = /high|critical/i.test(iv.risk_level || '')
  // The first affirmative option is the one you'll reach for most, so it's the
  // primary one. Rejection is a real decision too, so it stays a full tile.
  const primary = options.find((o) => optionWords(o).affirmative) || options[0]

  return (
    <div className="ask-card" data-dense={dense} data-featured={featured}>
      <div className="ask-card__head">
        <i className="ask-card__dot" aria-hidden />
        <p title={ask.agent_path || undefined}>{[who, age].filter(Boolean).join(', ')}</p>
        {iv.risk_level && (
          <span className="ask-card__risk" data-high={high}>
            {iv.risk_level.charAt(0).toUpperCase() + iv.risk_level.slice(1).toLowerCase()} risk
          </span>
        )}
        <span className="ask-card__acts">
          {count && <span className="ask-card__count">{count}</span>}
          <Tile
            variant="quiet"
            size="s"
            aria-expanded={expanded}
            onClick={() => setExpanded((v) => !v)}
          >
            <CaretRight aria-hidden data-open={expanded} />
            Details
          </Tile>
          {headerAction}
        </span>
      </div>

      <h3>{askTitle(ask)}</h3>

      {expanded && <Details ask={ask} who={who} />}

      {question ? (
        !expanded && <AskQuestions ask={ask} answering={answering} onAnswer={onAnswer} />
      ) : (
        <>
          {!expanded && summary && (
            <p className="selectable ask-card__summary" data-code>
              {summary}
            </p>
          )}
          {!expanded && iv.reason && <p className="selectable ask-card__why">{iv.reason}</p>}
          <div className="ask-card__options">
            {options.map((opt) => (
              <Tile
                key={opt}
                size="s"
                variant={opt === primary ? 'primary' : 'tile'}
                disabled={answering}
                onClick={() => !answering && onAnswer?.(ask, opt)}
              >
                {optionWords(opt).label}
              </Tile>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
