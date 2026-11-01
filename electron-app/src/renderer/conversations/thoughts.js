// What the model thought, as a message keeps it: one `thinking` event per model
// call, growing as the daemon streams it and closed by `thinking_done`, which also
// says how long it took and what it cost.

const openThought = (events) => events.findLast((e) => e.kind === 'thinking' && e.open)

export function withThought(events, text = '') {
  const open = openThought(events)
  if (open) return events.map((e) => (e === open ? { ...e, text: e.text + text } : e))
  return [...events, { kind: 'thinking', text, open: true, startedAt: Date.now() }]
}

// A provider that hides its thinking sends no deltas, so the count may be the first
// anyone hears of it. It still goes first: it came before the words.
export function thoughtEnded(events, { text, tokens, exact, seconds }) {
  const done = { kind: 'thinking', text, tokens, exact, seconds, open: false }
  const open = openThought(events)
  if (open) return events.map((e) => (e === open ? done : e))
  return [done, ...events]
}

const CHARS_PER_TOKEN = 4

// "Thinking… 6s · ≈110 tokens". No provider reports a count until the call ends, so
// this is worked out from the text so far. Gemini and Claude send a summary of their
// thinking, so it reads low until the real count replaces it.
export function thinkingLabel({ text = '' }, seconds) {
  const tokens = Math.round(text.length / CHARS_PER_TOKEN)
  const count = tokens ? ` · ≈${tokens.toLocaleString('en-US')} tokens` : ''
  return `Thinking… ${seconds}s${count}`
}

// "Thought for 22s · 1,240 tokens". The time is missing from a reopened chat, and
// the count from a task's steps; `≈` marks a count worked out from the text.
export function thoughtLabel({ tokens, exact = true, seconds }) {
  const time = seconds >= 1 ? `Thought for ${Math.round(seconds)}s` : 'Thought'
  if (!tokens) return time
  return `${time} · ${exact ? '' : '≈'}${tokens.toLocaleString('en-US')} tokens`
}
