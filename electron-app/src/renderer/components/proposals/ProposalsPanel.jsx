import React, { useEffect, useRef } from 'react'
import { Question, ShieldCheck } from '@phosphor-icons/react'
import { useAskRouting } from '../../hooks/useAskRouting'
import { useAsks } from '../../hooks/useAsks.js'
import { useNotifications } from '../../hooks/useNotifications.jsx'
import { agoFrom } from '../../lib/time'
import { useViewState } from '../../nav/useViewState'
import AskCard from '../asks/AskCard'
import { askerOf, isQuestion } from '../asks/askWords'
import { PageShell, Row, Section, Tile } from '../ui'
import ProposalCard from './ProposalCard'

// The Inbox: everything waiting on the user, in one place.
//
// Asks live here *unconditionally* while they are pending — whether they were
// raised by the chat you have open, a background task, or an agent whose
// daemon has since restarted. That is the point: an ask never expires and must
// never be something you can only reach by being in the right view. The card is
// the same one the owning view and the overlay use, so answering here is
// identical to answering there and every surface clears together.
//
// One question at a time gets the room: the oldest, or the one you picked.

function waiting(asks, proposals) {
  const answers = asks.length
  const parts = []
  if (answers) parts.push(`${answers} answer${answers === 1 ? '' : 's'}`)
  if (proposals) parts.push(`${proposals} suggestion${proposals === 1 ? '' : 's'}`)
  if (!parts.length) return 'Nothing is waiting on you.'
  return `Your agents are waiting on ${parts.join(' and ')}.`
}

export default function ProposalsPanel({ proposals, onRemoveProposal }) {
  const proposalList = [...proposals.values()]
  // One source of truth for asks: hydrated from GET /asks on connect (so a
  // dropped SSE frame or a daemon restart can't hide one) and kept live by the
  // stream.
  const { asks, answer, answering } = useAsks()
  const { isOnOwningView, goToAsk } = useAskRouting(asks)
  const [pickedId, setPickedId] = useViewState('askId', null)
  const oldestFirst = [...asks].sort((a, b) => (a.created_ts || 0) - (b.created_ts || 0))
  const featured = oldestFirst.find((a) => a.ask_id === pickedId) || oldestFirst[0]
  const others = oldestFirst.filter((a) => a !== featured)

  // When the user clicks an OS notification banner, NotificationsProvider sets
  // highlightId: bring that ask forward, or scroll to that suggestion.
  const { highlightId } = useNotifications() || {}
  const cardRefs = useRef(new Map())

  useEffect(() => {
    if (!highlightId) return undefined
    if (asks.some((a) => a.ask_id === highlightId)) setPickedId(highlightId)
    const el = cardRefs.current.get(highlightId)
    if (!el) return undefined
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    el.classList.add('ask-card--flash')
    const t = setTimeout(() => el.classList.remove('ask-card--flash'), 1800)
    return () => clearTimeout(t)
  }, [highlightId, asks, setPickedId])

  const keep = (id) => (el) => {
    if (el) cardRefs.current.set(id, el)
    else cardRefs.current.delete(id)
  }

  return (
    <PageShell title="Inbox" summary={waiting(asks, proposalList.length)} narrow>
      {!featured && proposalList.length === 0 && (
        <p className="ui-empty">
          Questions from your agents, and anything they need permission for, wait here until you
          answer.
        </p>
      )}

      {featured && (
        <Section title="Needs your answer">
          <div ref={keep(featured.ask_id)}>
            <AskCard
              featured
              ask={featured}
              onAnswer={answer}
              answering={answering === featured.ask_id}
              headerAction={
                !isOnOwningView(featured) && featured.surface !== 'background' ? (
                  <Tile variant="quiet" size="s" onClick={() => goToAsk(featured)}>
                    Open chat
                  </Tile>
                ) : null
              }
            />
          </div>
        </Section>
      )}

      {others.length > 0 && (
        <Section title="Also waiting">
          {others.map((ask) => {
            const Icon = isQuestion(ask) ? Question : ShieldCheck
            return (
              <Row
                key={ask.ask_id}
                icon={<Icon aria-hidden />}
                title={ask.title || 'Permission request'}
                detail={askerOf(ask)}
                meta={agoFrom(ask.created_ts)}
                onClick={() => setPickedId(ask.ask_id)}
              />
            )
          })}
        </Section>
      )}

      {proposalList.length > 0 && (
        <Section title="Suggestions">
          <div className="ui-stack">
            {proposalList.map((p) => (
              <div key={p.proposal_id} ref={keep(p.proposal_id)}>
                <ProposalCard proposal={p} onResolved={onRemoveProposal} />
              </div>
            ))}
          </div>
        </Section>
      )}
    </PageShell>
  )
}
