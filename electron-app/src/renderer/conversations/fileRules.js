// What a message's files say about themselves, and which of them can't go: pure rules
// over the tiles and what the chat's model takes (GET /models/files).

const WORDS = { image: 'images', pdf: 'PDFs', audio: 'audio', video: 'video' }

// A guess from the name and type, for the moment before the daemon has looked inside.
export function kindOf({ type = '', name = '' }) {
  const major = type.split('/')[0]
  if (major === 'image' || major === 'audio' || major === 'video') return major
  if (type === 'application/pdf' || /\.pdf$/i.test(name)) return 'pdf'
  return /\.hei[cf]$/i.test(name) ? 'image' : null
}

export function sizeLabel(bytes) {
  if (bytes < 1000) return `${bytes} bytes`
  if (bytes < 1e6) return `${Math.round(bytes / 1e3)} KB`
  if (bytes < 1e9) return `${(bytes / 1e6).toFixed(bytes < 1e7 ? 1 : 0)} MB`
  return `${(bytes / 1e9).toFixed(1)} GB`
}

export const lengthLabel = (seconds) => {
  const whole = Math.round(seconds)
  const two = (n) => String(n).padStart(2, '0')
  const [h, m, s] = [Math.floor(whole / 3600), Math.floor((whole % 3600) / 60), whole % 60]
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`
}

const rounded = (tokens) => {
  const step = tokens < 10_000 ? 100 : 1000
  return (Math.round(tokens / step) * step).toLocaleString('en-US')
}

// The line under a file's name.
export function detailOf(file) {
  const percent = file.progress ? ` ${Math.round(file.progress * 100)}%` : ''
  if (file.state === 'waiting') return 'Waiting'
  if (file.state === 'copying') return `Copying${percent}`
  if (file.state === 'working') return `Getting it ready${percent}`
  const length = file.seconds ? lengthLabel(file.seconds) : ''
  const pages = file.pages ? `${file.pages} ${file.pages === 1 ? 'page' : 'pages'}` : ''
  const tokens = file.tokens && file.kind !== 'image' ? `about ${rounded(file.tokens)} tokens` : ''
  return [length || pages || sizeLabel(file.size), tokens].filter(Boolean).join(', ')
}

const PASSING = ['video', 'audio', 'pdf']

// The room the next message has. A video, audio or PDF goes only with the answer to its
// own message, so those of the last message no longer take any.
export function roomLeft(usage, messages, window) {
  const last = messages.findLast((m) => m.role === 'user')
  const passing = (last?.files || []).filter((f) => PASSING.includes(f.kind))
  const released = passing.reduce((sum, f) => sum + (f.tokens || 0), 0)
  return window - Math.max(0, (usage?.used_tokens || 0) - released)
}

// Why each file can't be sent, by key. Files are taken in order, so it is the ones that
// went over a limit that are marked, and removing one can clear another.
export function problemsOf(files, rules, { model, left }) {
  const problems = {}
  let images = 0
  let bytes = 0
  let tokens = 0
  for (const file of files) {
    const why = () => {
      if (file.state === 'failed') return file.problem || 'This file can’t be used.'
      if (!rules) return ''
      if (file.kind && !rules.accepts.includes(file.kind)) {
        return `${model} can’t take ${WORDS[file.kind]}`
      }
      if (file.kind === 'image' && images >= rules.images) {
        return `Over the limit of ${rules.images} images`
      }
      if (file.state !== 'ready') return ''
      if (file.sent_size > rules.total_bytes) return 'Too large to send, even made smaller'
      if (bytes + file.sent_size > rules.total_bytes) return 'Too large to send with the others'
      if (tokens + file.tokens > left) {
        const free = Math.max(0, left - tokens)
        return `Needs about ${rounded(file.tokens)} tokens, ${rounded(free)} left`
      }
      return ''
    }
    const problem = why()
    if (problem) problems[file.key] = problem
    else {
      images += file.kind === 'image' ? 1 : 0
      bytes += file.sent_size || 0
      tokens += file.tokens || 0
    }
  }
  return problems
}
