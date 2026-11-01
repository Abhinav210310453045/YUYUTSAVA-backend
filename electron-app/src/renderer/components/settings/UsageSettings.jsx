import React, { useCallback, useEffect, useState } from 'react'
import { getUsageSessions, getUsageSummary } from '../../api/client'
import { modelLabel } from '../../api/models'
import { fmtCost, fmtPct, fmtTokens } from '../chat/ContextAside'
import { Alert, Segmented, Setting } from '../ui'
import './UsageSettings.css'

// Settings → Usage: what every session has spent.
//
// Two calls per range: /usage/summary (totals + per-model + a per-day series,
// so the three views cannot disagree) and /usage/sessions (per-conversation,
// most recently active first). No charting dependency — the bars are divs.
//
// The honesty rule from the live panel carries over: a model with no price
// entry makes a total an undercount, so it is labelled rather than presented
// as a confident figure.

const RANGES = [
  { value: '24h', label: '24 hours', seconds: 24 * 3600 },
  { value: '7d', label: '7 days', seconds: 7 * 24 * 3600 },
  { value: '30d', label: '30 days', seconds: 30 * 24 * 3600 },
  { value: 'all', label: 'All', seconds: null },
]

const tokensOf = (row) => row.input_tokens + row.output_tokens

// Per-day use. The latest day stands out, the way the eye reads a chart like this.
function DayChart({ rows }) {
  const max = Math.max(1, ...rows.map(tokensOf))
  return (
    <>
      <div className="usage-chart" role="img" aria-label="Use per day">
        {rows.map((r) => (
          <i
            key={r.key}
            style={{ height: `${Math.max(2, (tokensOf(r) / max) * 100)}%` }}
            title={`${r.key}: ${fmtTokens(tokensOf(r))} tokens, ${r.calls} calls`}
          />
        ))}
      </div>
      <div className="usage-axis">
        <span>{rows[0].key}</span>
        <span>{rows[rows.length - 1].key}</span>
      </div>
    </>
  )
}

function ModelBars({ rows }) {
  const max = Math.max(1, ...rows.map(tokensOf))
  return rows.map((r) => (
    <div key={r.key} className="usage-model" title={r.key}>
      <span>{r.key ? modelLabel(r.key) : 'Unknown'}</span>
      <div className="usage-model__track">
        <i style={{ width: `${Math.max(2, (tokensOf(r) / max) * 100)}%` }} />
      </div>
      <span className="usage-model__count">{fmtTokens(tokensOf(r))}</span>
    </div>
  ))
}

// Work no chat asked for, like writing the home page's starters.
const chatName = (row) =>
  !row.title || row.title === 'unattributed' ? 'Background work' : row.title

function ChatTable({ rows }) {
  return (
    <div className="usage-table">
      <table>
        <thead>
          <tr>
            <th>Chat</th>
            <th>Calls</th>
            <th>Sent</th>
            <th>Received</th>
            <th>Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const cached = r.cache_read_tokens / Math.max(1, r.input_tokens)
            return (
              <tr key={r.thread_id || 'unattributed'}>
                <td
                  title={[
                    r.title || r.thread_id,
                    (r.models || []).join(', '),
                    r.cache_read_tokens ? `${fmtPct(cached)} from cache` : '',
                  ]
                    .filter(Boolean)
                    .join('\n')}
                >
                  {chatName(r)}
                </td>
                <td className="num">{r.calls}</td>
                <td>{fmtTokens(r.input_tokens)}</td>
                <td>{fmtTokens(r.output_tokens)}</td>
                <td>{r.priced ? fmtCost(r.est_cost_usd, true) : 'No price'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Stats({ totals, unpriced }) {
  const cost =
    unpriced.length && !totals.est_cost_usd
      ? 'No price yet'
      : `≈ ${fmtCost(totals.est_cost_usd, true)}`
  const stats = [
    [totals.calls.toLocaleString(), 'Model calls'],
    [fmtTokens(totals.input_tokens), 'Tokens sent'],
    [fmtTokens(totals.output_tokens), 'Tokens received'],
    ...(totals.thinking_tokens ? [[fmtTokens(totals.thinking_tokens), 'Spent thinking']] : []),
    [cost, 'Estimated cost'],
  ]
  return (
    <div className="usage-stats">
      {stats.map(([value, label]) => (
        <div key={label}>
          <b>{value}</b>
          <span>{label}</span>
        </div>
      ))}
    </div>
  )
}

export default function UsageSettings() {
  const [range, setRange] = useState('7d')
  const [data, setData] = useState(null)
  const [error, setError] = useState(false)

  const load = useCallback(() => {
    const spec = RANGES.find((r) => r.value === range) || RANGES[1]
    // The API takes epoch SECONDS.
    const since = spec.seconds ? Math.floor(Date.now() / 1000 - spec.seconds) : null
    let alive = true
    Promise.all([getUsageSummary(since), getUsageSessions(since, 100)])
      .then(([summary, sessions]) => {
        if (!alive) return
        setData({ summary, sessions: sessions?.rows || [] })
        setError(false)
      })
      .catch(() => {
        if (alive) setError(true)
      })
    return () => {
      alive = false
    }
  }, [range])

  useEffect(() => load(), [load])

  const totals = data?.summary?.totals || {}
  const unpriced = data?.summary?.unpriced_models || []
  const byDay = data?.summary?.by_day || []
  const byModel = data?.summary?.by_model || []
  const sessions = data?.sessions || []

  return (
    <>
      <Setting title="Your use" about="Costs are estimates.">
        <Segmented label="Time range" options={RANGES} value={range} onChange={setRange} />
        {error && <p className="settings__note">This could not be read right now.</p>}
        {!error && !data && <p className="settings__note">Loading</p>}
        {data && !totals.calls && <p className="settings__note">Nothing in this time range.</p>}
        {totals.calls > 0 && <Stats totals={totals} unpriced={unpriced} />}
        {totals.calls > 0 && byDay.length > 1 && <DayChart rows={byDay} />}
        {unpriced.length > 0 && (
          <Alert title={`${unpriced.map(modelLabel).join(', ')} has no price yet.`}>
            Its use is counted, but it is left out of the cost above. To add a price, edit{' '}
            <code>~/.yuyutsava/model_prices.json</code>.
          </Alert>
        )}
      </Setting>
      {totals.calls > 0 && byModel.length > 0 && (
        <Setting title="By model" about="Which models did the most.">
          <ModelBars rows={byModel} />
        </Setting>
      )}
      {totals.calls > 0 && sessions.length > 0 && (
        <Setting
          title="By chat"
          about="The cost assumes full price for cached text, so a real bill can be lower. Deleting a chat removes it from here."
        >
          <ChatTable rows={sessions} />
        </Setting>
      )}
    </>
  )
}
