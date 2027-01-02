// Characterization tests for the conversation store (R-UI-02): what every chat
// surface — chat panel, voice, TODO-card tinker chat — sees for each frame the
// daemon sends and each action the user takes. Written against the store
// before it was split, so the split has to keep them green.
//
// The socket, the history API, audio and the mic are replaced; the store's own
// logic (and the real TokenSmoother) runs.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const h = vi.hoisted(() => ({ clients: [], connected: true, history: { messages: [] } }))

vi.mock('../api/converse', () => ({
  ConverseClient: class {
    constructor(handlers, opts) {
      this.handlers = handlers
      this.opts = opts
      this.sent = []
      this.since = null
      this.resume = opts.resumeId
      h.clients.push(this)
    }
    connect() {}
    disconnect() {
      this.closed = true
    }
    setSinceSeq(s) {
      this.since = s
    }
    setResumeId(id) {
      this.resume = id
    }
    sendText(text, context, files = []) {
      this.sent.push(['text', text, context, ...(files.length ? [files] : [])])
      return h.connected
    }
    sendMeanwhile({ id, text }) {
      this.sent.push(['meanwhile', text])
      this.lastMeanwhile = id
    }
    takeBack(id) {
      if (id) this.sent.push(['take back'])
    }
    answerAsk(text, id) {
      this.sent.push(['answer', text, id])
    }
    chooseModel(caseId, what, model) {
      this.sent.push(['choose', caseId, what, model])
      return h.connected
    }
    interrupt() {
      this.sent.push(['interrupt'])
    }
    retry() {
      this.sent.push(['retry'])
      return h.connected
    }
    sendAudio() {}
    endAudio() {}
  },
}))
vi.mock('../api/client', () => ({
  getBase: () => 'http://daemon',
  getSessionMessages: vi.fn(async () => h.history),
}))
vi.mock('../audio', () => ({
  audioPlayer: {
    isPlaying: () => false,
    isPaused: () => false,
    stop: vi.fn(),
    enqueuePcm: vi.fn(),
    onChange: () => () => {},
    ensureContext: async () => {},
  },
  base64ToInt16: () => new Int16Array([1, 2, 3]),
}))
vi.mock('../audio/capture', () => ({ MicCapture: class {} }))

const { acquireSession, _sessionsForTest } = await import('./sessions')
const { ConversationSession } = await import('./session')
const { isThreadVisible, subscribeSessionModels } = await import('./presence')

let keyN = 0
function session(opts = {}) {
  const s = acquireSession(`test-${++keyN}`, opts)
  s.retain()
  return { s, client: h.clients[h.clients.length - 1] }
}
const msgs = (s) => s.getSnapshot().messages
const frame = (s, msg) => s._onMessage(msg)

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('requestAnimationFrame', (cb) => setTimeout(() => cb(performance.now()), 16))
  vi.stubGlobal('cancelAnimationFrame', (id) => clearTimeout(id))
  h.connected = true
  h.history = { messages: [] }
})
afterEach(() => {
  for (const s of _sessionsForTest().values()) s.dispose()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('the handshake', () => {
  it('pins the thread it landed on and adopts the running state', () => {
    const { s, client } = session()
    frame(s, { type: 'hello', thread_id: 'th-1', session_id: 'se-1', run: { status: 'running' } })
    expect(s.resumeId).toBe('th-1')
    expect(client.resume).toBe('th-1')
    expect(s.getSnapshot().busy).toBe(true)
  })

  it('keeps a live usage reading rather than a null one', () => {
    const { s } = session()
    frame(s, { type: 'usage', tokens: 5 })
    frame(s, { type: 'hello', thread_id: 't', usage: null })
    expect(s.getSnapshot().usage).toEqual({ type: 'usage', tokens: 5 })
  })

  it('moves the resume cursor on sequenced frames, never on hello', () => {
    const { s, client } = session()
    frame(s, { type: 'token', text: 'a', seq: 7 })
    frame(s, { type: 'hello', thread_id: 't', seq: 99 })
    expect(s.lastSeq).toBe(7)
    expect(client.since).toBe(7)
  })

  it('moves the visible-thread marker to the thread it landed on', () => {
    const { s } = session({ resumeId: 'old' })
    s.setVisible(true)
    expect(isThreadVisible('old')).toBe(true)
    frame(s, { type: 'hello', thread_id: 'new' })
    expect(isThreadVisible('old')).toBe(false)
    expect(isThreadVisible('new')).toBe(true)
  })
})

describe('a turn', () => {
  it('splits prose around a tool call and hangs the result on the calling block', () => {
    const { s } = session()
    frame(s, { type: 'token', text: 'Looking' })
    frame(s, { type: 'tool_call', name: 'tr_ls', args: { path: '.' } })
    frame(s, { type: 'tool_result', name: 'tr_ls', preview: 'a.txt' })
    frame(s, { type: 'token', text: 'Found it' })
    frame(s, { type: 'turn_end' })
    const [first, second] = msgs(s)
    expect(first.text).toBe('Looking')
    expect(first.events.map((e) => e.kind)).toEqual(['tool_call', 'tool_result'])
    expect(first.streaming).toBe(false)
    expect(second.text).toBe('Found it')
    expect(second.streaming).toBe(false)
    expect(s.getSnapshot().busy).toBe(false)
  })

  it('keeps a tool call that has no prose before it', () => {
    const { s } = session()
    frame(s, { type: 'tool_call', name: 'tr_ls', args: {} })
    frame(s, { type: 'tool_result', name: 'tr_ls', preview: 'a.txt' })
    frame(s, { type: 'tool_call', name: 'tr_read', args: {} })
    const events = msgs(s).flatMap((m) => m.events)
    expect(events.map((e) => e.kind)).toEqual(['tool_call', 'tool_result', 'tool_call'])
  })

  it('keeps a helper out of the reply, joining what it says into one step', () => {
    const { s } = session()
    frame(s, { type: 'token', text: 'Asking', ns: [] })
    frame(s, { type: 'token', text: 'hel', ns: ['tools:1'] })
    frame(s, { type: 'token', text: 'lo', ns: ['tools:1'] })
    frame(s, { type: 'turn_end' })
    const [m] = msgs(s)
    expect(m.text).toBe('Asking')
    expect(m.events).toEqual([{ kind: 'subagent_text', ns: ['tools:1'], text: 'hello' }])
  })

  it('attaches images and artifacts to the reply in flight', () => {
    const { s } = session()
    frame(s, { type: 'image', visual_id: 'v', url: '/visuals/v', kind: 'chart' })
    frame(s, { type: 'artifact', artifact_id: 'a', url: '/artifacts/a', kind: 'file' })
    const [m] = msgs(s)
    expect(m.images.map((i) => i.visual_id)).toEqual(['v'])
    expect(m.artifacts.map((a) => a.attachment_id)).toEqual(['a'])
  })

  it('uses final text only when nothing streamed', () => {
    const { s } = session()
    frame(s, { type: 'final', text: 'from the replay' })
    expect(msgs(s).map((m) => m.text)).toEqual(['from the replay'])

    const other = session().s
    frame(other, { type: 'token', text: 'streamed' })
    frame(other, { type: 'final', text: 'last block only' })
    expect(msgs(other).map((m) => m.text)).toEqual(['streamed'])
  })

  it('shows a log with no block to hang on, and every notice, as its own row', () => {
    const { s } = session()
    frame(s, { type: 'log', text: 'no assistant text' })
    frame(s, { type: 'notice', text: 'retrying', level: 'warning' })
    expect(msgs(s).map((m) => [m.role, m.text, m.level])).toEqual([
      ['notice', 'no assistant text', 'info'],
      ['notice', 'retrying', 'warning'],
    ])
  })

  it('a notice keeps its code and actions', () => {
    const { s } = session()
    const actions = [
      { id: 'retry', label: 'Retry' },
      { id: 'new_chat', label: 'New chat' },
    ]
    frame(s, {
      type: 'notice',
      text: 'could not answer',
      level: 'error',
      code: 'empty_turn',
      actions,
    })
    expect(msgs(s).at(-1)).toMatchObject({ role: 'notice', code: 'empty_turn', actions })
  })

  it('an error ends the turn with a visible error bubble', () => {
    const { s } = session()
    frame(s, { type: 'turn_start', text: 'hi' })
    frame(s, { type: 'error', message: 'boom' })
    const last = msgs(s).at(-1)
    expect([last.text, last.error]).toEqual(['boom', true])
    expect(s.getSnapshot().busy).toBe(false)
  })

  it('a low-confidence transcript gets a clarify bubble', () => {
    const { s } = session()
    frame(s, { type: 'clarify', message: 'say again?' })
    expect(msgs(s).at(-1)).toMatchObject({ role: 'assistant', text: 'say again?', clarify: true })
  })

  it('a spoken reply is played and kept for replay', () => {
    const { s } = session()
    frame(s, { type: 'token', text: 'hi' })
    frame(s, { type: 'audio_chunk', pcm: 'AAA', sample_rate: 16000 })
    const m = msgs(s)[0]
    expect(m.audioChunks).toHaveLength(1)
    expect(m.audioSampleRate).toBe(16000)
  })
})

describe('the user side', () => {
  it('does not echo back a turn this view sent itself', () => {
    const { s, client } = session()
    expect(s.send('hello')).toBe(true)
    frame(s, { type: 'turn_start', text: 'hello' })
    expect(msgs(s).filter((m) => m.role === 'user')).toHaveLength(1)
    expect(client.sent).toEqual([['text', 'hello', null]])
  })

  it('renders a turn another view started, without its selection block', () => {
    const { s } = session()
    frame(s, {
      type: 'turn_start',
      text: '<selection-context>\n[card]\n</selection-context>\n\nwhat next?',
    })
    expect(msgs(s).map((m) => [m.role, m.text])).toEqual([['user', 'what next?']])
  })

  it('files go with the words, or without any, and wait with them mid-turn', async () => {
    const { s, client } = session()
    const files = [{ id: 'f1', kind: 'image', name: 'a.png' }]
    expect(s.send('', { files })).toBe(true)
    frame(s, { type: 'turn_start', text: '', files })
    expect(msgs(s).map((m) => [m.text, m.files])).toEqual([['', files]])
    s.send('and this', { files })
    frame(s, { type: 'turn_end' })
    await vi.advanceTimersByTimeAsync(1)
    expect(client.sent).toEqual([
      ['text', '', null, files],
      ['text', 'and this', null, files],
    ])
  })

  it('files that went with what was said show on it', () => {
    const { s } = session()
    const files = [{ id: 'f1', kind: 'image', name: 'a.png' }]
    frame(s, { type: 'transcript', text: 'what is this' })
    frame(s, { type: 'turn_start', text: 'what is this', files })
    expect(msgs(s).map((m) => [m.text, m.files])).toEqual([['what is this', files]])
  })

  it('a spoken utterance becomes the user turn', () => {
    const { s } = session()
    frame(s, { type: 'transcript', text: 'turn on the lights' })
    expect(msgs(s).map((m) => m.text)).toEqual(['turn on the lights'])
    expect(s.getSnapshot().busy).toBe(true)
  })

  it('a message typed mid-turn goes to the agent, and as its own if the turn ends first', () => {
    const { s, client } = session()
    s.send('first')
    expect(s.send('second')).toBe(true)
    expect(s.getSnapshot().queued).toMatchObject({ text: 'second', context: null, files: [] })
    frame(s, { type: 'turn_end' })
    vi.runOnlyPendingTimers()
    expect(client.sent.map((x) => x.slice(0, 2))).toEqual([
      ['text', 'first'],
      ['meanwhile', 'second'],
      ['text', 'second'],
    ])
    expect(s.getSnapshot().queued).toBe(null)
  })

  it('once the agent read it, it is in the conversation and not sent again', () => {
    const { s, client } = session()
    s.send('first')
    frame(s, { type: 'token', text: 'working' })
    s.send('second')
    frame(s, { type: 'said_meanwhile', id: 'something else' })
    expect(s.getSnapshot().queued).not.toBe(null)
    frame(s, { type: 'said_meanwhile', id: client.lastMeanwhile })
    frame(s, { type: 'token', text: 'answer' })
    frame(s, { type: 'turn_end' })
    vi.runOnlyPendingTimers()
    expect(msgs(s).map((m) => m.text)).toEqual(['first', 'working', 'second', 'answer'])
    expect(client.sent.map((x) => x[0])).toEqual(['text', 'meanwhile'])
  })

  it('a second one joins the first, and what is discarded is taken back', () => {
    const { s, client } = session()
    s.send('first')
    s.send('second')
    s.send('third')
    expect(s.getSnapshot().queued.text).toBe('second\n\nthird')
    s.actions.discardQueued()
    expect(client.sent.map((x) => x[0])).toEqual([
      'text',
      'meanwhile',
      'take back',
      'meanwhile',
      'take back',
    ])
    expect(s.getSnapshot().queued).toBe(null)
  })

  it('retry sends the retry frame and no user bubble; refused mid-turn', () => {
    const { s, client } = session()
    expect(s.retry()).toBe(true)
    expect(client.sent).toEqual([['retry']])
    expect(s.getSnapshot().busy).toBe(true)
    expect(msgs(s)).toEqual([])
    expect(s.retry()).toBe(false)
    expect(client.sent).toEqual([['retry']])
  })

  it('says so when the daemon is not connected', () => {
    h.connected = false
    const { s } = session()
    expect(s.send('hi')).toBe(false)
    expect(msgs(s).at(-1)).toMatchObject({ role: 'assistant', error: true })
  })

  it('an empty message is not sent', () => {
    const { s, client } = session()
    expect(s.send('   ')).toBe(false)
    expect(client.sent).toEqual([])
  })
})

describe('asks', () => {
  it('queues every question, answers by id, and clears them when the turn ends', () => {
    const { s, client } = session()
    frame(s, { type: 'ask', ask: { ask_id: 'a1', body: 'one?' } })
    frame(s, { type: 'ask', ask: { ask_id: 'a2', body: 'two?' } })
    expect(s.getSnapshot().pendingAsks.map((a) => a.ask_id)).toEqual(['a1', 'a2'])
    expect(s.getSnapshot().pendingAsk.ask_id).toBe('a1')

    s.answerAsk('yes', 'a2')
    expect(client.sent.at(-1)).toEqual(['answer', 'yes', 'a2'])
    expect(s.getSnapshot().pendingAsks.map((a) => a.ask_id)).toEqual(['a1'])

    frame(s, { type: 'ask_resolved', ask_id: 'a1' })
    expect(s.getSnapshot().pendingAsk).toBe(null)

    frame(s, { type: 'ask', ask: { ask_id: 'a3' } })
    frame(s, { type: 'turn_end' })
    expect(s.getSnapshot().pendingAsks).toEqual([])
  })

  it('a re-sent ask replaces its earlier copy instead of duplicating it', () => {
    const { s } = session()
    frame(s, { type: 'ask', ask: { ask_id: 'a1', body: 'v1' } })
    frame(s, { type: 'ask', ask: { ask_id: 'a1', body: 'v2' } })
    expect(s.getSnapshot().pendingAsks).toEqual([{ ask_id: 'a1', body: 'v2' }])
  })
})

// A chat left running and opened again: the daemon replays the running turn while
// history, which already holds part of it, loads beside it. Whichever lands first,
// the turn must show once, under the turns before it.
describe('reopening a chat with a turn running', () => {
  const history = {
    messages: [
      { role: 'user', text: 'first', ts: 100 },
      { role: 'assistant', text: 'first answer', ts: 101 },
      { role: 'user', text: 'second', ts: 200 },
      { role: 'assistant', text: 'part of it', ts: 201 },
    ],
  }
  const hello = {
    type: 'hello',
    thread_id: 'th',
    session_id: 'th',
    run: { status: 'running', text: 'second' },
    replay_from: 199,
  }
  const replay = (s) => {
    frame(s, { type: 'turn_start', seq: 2, text: 'second' })
    frame(s, { type: 'token', seq: 3, text: 'part of it' })
    s._flushSmoother()
  }
  const said = (s) => msgs(s).map((m) => m.text)
  const expected = ['first', 'first answer', 'second', 'part of it']

  it('shows the turn once when history lands first', async () => {
    h.history = history
    const { s } = session({ resumeId: 'th', origin: 'ui' })
    await vi.advanceTimersByTimeAsync(0)
    frame(s, hello)
    replay(s)
    expect(said(s)).toEqual(expected)
  })

  it('shows the turn once when the replay lands first', async () => {
    h.history = history
    const { s } = session({ resumeId: 'th', origin: 'ui' })
    frame(s, hello)
    replay(s)
    await vi.advanceTimersByTimeAsync(0)
    expect(said(s)).toEqual(expected)
  })

  it('keeps what a long turn has lost from the replay ring', async () => {
    // The ring holds 500 frames, so the replay starts part-way through the turn:
    // only rows from there on are rebuilt, and the rest stay.
    h.history = history
    const { s } = session({ resumeId: 'th', origin: 'ui' })
    await vi.advanceTimersByTimeAsync(0)
    frame(s, { ...hello, replay_from: 200.5 })
    frame(s, { type: 'token', seq: 900, text: 'part of it' })
    s._flushSmoother()
    expect(said(s)).toEqual(expected)
  })

  it('leaves history alone when nothing is being replayed', async () => {
    h.history = history
    const { s } = session({ resumeId: 'th', origin: 'ui' })
    frame(s, { ...hello, run: null, replay_from: null })
    await vi.advanceTimersByTimeAsync(0)
    expect(said(s)).toEqual(expected)
  })

  it('still ignores history once a live chat has moved on', async () => {
    const { s } = session({ resumeId: 'th', origin: 'ui' })
    s.state.messages = [{ id: 'mine', role: 'user', text: 'typed already' }]
    h.history = history
    await vi.advanceTimersByTimeAsync(0)
    expect(said(s)).toEqual(['typed already'])
  })
})

describe('opening a chat that is already open', () => {
  const started = () => {
    const { s } = session({ origin: 'ui' })
    frame(s, { type: 'hello', thread_id: 'th-1', session_id: 'se-1', run: { status: 'running' } })
    return s
  }

  it('finds a chat started here, which has no resumeId in its key', () => {
    const s = started()
    const before = h.clients.length
    expect(acquireSession('ui|||se-1', { origin: 'ui', resumeId: 'se-1' })).toBe(s)
    expect(h.clients.length).toBe(before)
  })

  it('finds it by thread as well as by session', () => {
    const s = started()
    expect(acquireSession('other', { origin: 'ui', resumeId: 'th-1' })).toBe(s)
  })

  it('does not hand a voice view the chat session of another surface', () => {
    const s = started()
    expect(acquireSession('voice|||se-1', { origin: 'voice', resumeId: 'se-1' })).not.toBe(s)
  })

  it('does not find a chat that has since been reset to a new one', () => {
    const s = started()
    s.newSession()
    expect(acquireSession('ui|||se-1', { origin: 'ui', resumeId: 'se-1' })).not.toBe(s)
  })
})

describe('history and lifecycle', () => {
  it('hydrates a resumed thread from its history', async () => {
    h.history = {
      messages: [
        { role: 'user', text: '<selection-context>\nx\n</selection-context>\n\nhi' },
        { role: 'assistant', text: 'hello', audio_url: '/voice/1.wav', artifacts: [{ id: 1 }] },
      ],
    }
    const { s } = session({ resumeId: 'th-9' })
    await vi.runAllTimersAsync()
    expect(msgs(s).map((m) => [m.role, m.text])).toEqual([
      ['user', 'hi'],
      ['assistant', 'hello'],
    ])
    expect(msgs(s)[1].audioUrl).toBe('http://daemon/voice/1.wav')
    expect(msgs(s)[1].artifacts).toEqual([{ id: 1 }])
  })

  it('one session per key, until it is disposed', () => {
    const a = acquireSession('same-key')
    expect(acquireSession('same-key')).toBe(a)
    a.dispose()
    expect(acquireSession('same-key')).not.toBe(a)
  })

  it('an unwatched, idle session lets go after the idle window; a busy one holds on', () => {
    const idle = acquireSession('idle-key')
    const busy = acquireSession('busy-key')
    busy._onMessage({ type: 'turn_start', text: 'working' })
    vi.advanceTimersByTime(11 * 60 * 1000)
    expect(idle.disposed).toBe(true)
    expect(busy.disposed).toBe(false)
  })

  it('beyond the cap, the least recently touched idle sessions are evicted', () => {
    const first = acquireSession('evict-0')
    for (let i = 1; i <= 24; i += 1) acquireSession(`evict-${i}`)
    expect(first.disposed).toBe(true)
    expect(_sessionsForTest().size).toBeLessThanOrEqual(24)
  })

  it('a new session in place drops the thread and reconnects', () => {
    const { s, client } = session({ resumeId: 'th-1' })
    frame(s, { type: 'token', text: 'x' })
    s.send('first')
    s.send('queued for the old thread')
    s.newSession()
    expect(s.getSnapshot().queued).toBe(null)
    expect(client.closed).toBe(true)
    expect(s.resumeId).toBe(null)
    expect(msgs(s)).toEqual([])
    expect(h.clients.at(-1)).not.toBe(client)
  })

  it('is a class every surface can construct', () => {
    expect(typeof ConversationSession).toBe('function')
  })
})

describe('a model that does not answer', () => {
  const trouble = (more = {}) => ({
    type: 'model_trouble',
    case: 'c1',
    state: 'asking',
    outcome: '',
    title: 'Hydrogen is busy',
    model: { ref: 'vertex/hydrogen', label: 'Hydrogen' },
    suggestions: [],
    ...more,
  })

  it('shows the prompt as it stands, and takes it away when it is over', () => {
    const { s } = session()
    frame(s, trouble())
    expect(s.getSnapshot().trouble.title).toBe('Hydrogen is busy')
    frame(s, trouble({ state: 'trying', tries: 2 }))
    expect(s.getSnapshot().trouble.tries).toBe(2)
    frame(s, trouble({ state: 'over', outcome: 'answered' }))
    expect(s.getSnapshot().trouble).toBeNull()
  })

  it('sends the choice for the prompt it was made on', () => {
    const { s, client } = session()
    frame(s, trouble())
    s.actions.answerTrouble(s.getSnapshot().trouble, 'use', 'vertex/flash')
    s.actions.answerTrouble(s.getSnapshot().trouble, 'keep')
    expect(client.sent).toEqual([
      ['choose', 'c1', 'use', 'vertex/flash'],
      ['choose', 'c1', 'keep', ''],
    ])
  })

  it('says when the chat has moved to another model', () => {
    const { s } = session()
    const heard = vi.fn()
    const stop = subscribeSessionModels(heard)
    frame(s, { type: 'hello', thread_id: 't', session_id: 'se-1' })
    frame(s, trouble())
    frame(s, trouble({ state: 'over', outcome: 'answered' }))
    expect(heard).not.toHaveBeenCalled()
    frame(s, trouble({ state: 'over', outcome: 'switched' }))
    expect(heard).toHaveBeenCalledWith('se-1')
    stop()
  })

  it.each([
    ['the turn ends', { type: 'turn_end' }],
    ['the turn fails', { type: 'error', message: 'x' }],
    ['the daemon says nothing is running', { type: 'hello', thread_id: 't', run: null }],
  ])('leaves no prompt behind when %s', (_when, last) => {
    const { s } = session()
    frame(s, { type: 'turn_start', text: 'hi' })
    frame(s, trouble())
    frame(s, last)
    expect(s.getSnapshot().trouble).toBeNull()
  })

  it('clears a reply that broke off, and only that one', () => {
    const { s } = session()
    frame(s, { type: 'token', text: 'Looking' })
    frame(s, { type: 'tool_call', id: 'c', name: 'tr_ls', args: {} })
    frame(s, { type: 'tool_result', id: 'c', name: 'tr_ls', preview: 'a.txt' })
    frame(s, { type: 'thinking', text: 'half a tho' })
    frame(s, { type: 'token', text: 'The answ' })
    frame(s, { type: 'restart' })
    frame(s, { type: 'token', text: 'The answer is a.txt' })
    frame(s, { type: 'turn_end' })
    const [first, second] = msgs(s)
    expect(first.text).toBe('Looking')
    expect(first.events.map((e) => e.kind)).toEqual(['tool_call', 'tool_result'])
    expect(second.text).toBe('The answer is a.txt')
    expect(second.events).toEqual([])
  })

  it('clears only the helper whose reply broke off', () => {
    const { s } = session()
    frame(s, { type: 'token', text: 'half', ns: 'tools:1' })
    frame(s, { type: 'restart', ns: 'tools:1' })
    frame(s, { type: 'token', text: 'whole', ns: 'tools:1' })
    expect(msgs(s)[0].events).toEqual([{ kind: 'subagent_text', ns: 'tools:1', text: 'whole' }])
  })
})
