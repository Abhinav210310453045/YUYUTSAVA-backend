import React, { useState } from 'react'
import { respondProposal } from '../../api/client'
import '../asks/askCard.css'
import { Tile } from '../ui'
import CountdownBadge from './CountdownBadge'

// Something an agent would like to do. Same shape as a question, but it times out:
// if nobody answers, it doesn't happen.
export default function ProposalCard({ proposal, onResolved }) {
  const [loading, setLoading] = useState(null)
  const [modifying, setModifying] = useState(false)
  const [editedText, setEditedText] = useState(proposal.proposed)

  async function respond(decision, edited = null) {
    setLoading(decision)
    try {
      await respondProposal(proposal.proposal_id, decision, edited)
      onResolved(proposal.proposal_id)
    } catch (e) {
      console.error(e)
    } finally {
      setLoading(null)
    }
  }

  const choice = (decision, label, variant = 'tile') => (
    <Tile
      key={decision}
      size="s"
      variant={variant}
      disabled={!!loading}
      onClick={() => respond(decision)}
    >
      {label}
    </Tile>
  )

  const who = [proposal.subagent || 'An agent', proposal.topic].filter(Boolean).join(', ')
  return (
    <div className="ask-card">
      <div className="ask-card__head">
        <p title={proposal.agent_path || undefined}>
          {proposal.urgency >= 3 ? `Urgent, ${who}` : who}
        </p>
        <span className="ask-card__expires">
          Ends in <CountdownBadge expiresTs={proposal.expires_ts} />
        </span>
      </div>
      <h3>{proposal.summary}</h3>
      {modifying ? (
        <textarea
          className="selectable ask-card__proposed"
          aria-label="What it should do"
          value={editedText}
          onChange={(e) => setEditedText(e.target.value)}
          rows={3}
        />
      ) : (
        <div className="selectable ask-card__proposed">{proposal.proposed}</div>
      )}
      <div className="ask-card__options">
        {modifying ? (
          <>
            <Tile
              size="s"
              variant="primary"
              disabled={!!loading}
              onClick={() => respond('modify', editedText)}
            >
              Do this instead
            </Tile>
            <Tile size="s" variant="quiet" onClick={() => setModifying(false)}>
              Cancel
            </Tile>
          </>
        ) : (
          <>
            {choice('approve', 'Approve', 'primary')}
            {choice('approve_remember', 'Approve and remember')}
            <Tile size="s" disabled={!!loading} onClick={() => setModifying(true)}>
              Change it
            </Tile>
            {choice('skip', 'Skip')}
            {choice('skip_remember', 'Skip and remember', 'quiet')}
          </>
        )}
      </div>
    </div>
  )
}
