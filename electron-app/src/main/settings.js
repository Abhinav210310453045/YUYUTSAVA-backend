const fs = require('fs')
const os = require('os')
const path = require('path')

// The settings the app reads and writes are the ones the terminal and the daemon
// use: ~/.yuyutsava/settings.toml, or the .env beside it for someone who still
// keeps them there (yuyutsava/config/source.py::active_source). This process
// needs some before there is a daemon to ask, the port to reach it on for one,
// so it reads the files itself. Reading never creates one.

const SETTING = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/

function homeDir() {
  return process.env.YUYUTSAVA_HOME || path.join(os.homedir(), '.yuyutsava')
}
const tomlPath = () => path.join(homeDir(), 'settings.toml')
const envPath = () => path.join(homeDir(), '.env')

function linesOf(file) {
  try {
    return fs.readFileSync(file, 'utf8').split('\n')
  } catch (e) {
    if (e.code === 'ENOENT') return []
    throw e
  }
}

// The value on the right of `KEY =`. settings.toml holds one plain value a line,
// quoted; a hand-written number or an unquoted .env value is taken as it stands.
function valueOf(raw) {
  const text = raw.trim()
  const quoted = text.match(/^("(?:[^"\\]|\\.)*"|'[^']*')/)
  if (!quoted) return text.replace(/\s+#.*$/, '')
  if (text[0] === "'") return quoted[1].slice(1, -1)
  try {
    return JSON.parse(quoted[1])
  } catch {
    return quoted[1].slice(1, -1)
  }
}

function settingsIn(file) {
  const found = {}
  for (const line of linesOf(file)) {
    const setting = line.match(SETTING)
    if (setting && !(file === tomlPath() && setting[1] === 'version')) {
      found[setting[1]] = valueOf(setting[2])
    }
  }
  return found
}

// settings.toml wins over the .env, as it does when the daemon starts.
function readSettings() {
  return { ...settingsIn(envPath()), ...settingsIn(tomlPath()) }
}

// Model settings live in models.toml now, changed through the daemon's /models
// API (Settings → Models). A model key written here would be read only by a
// daemon without models.toml, and silently ignored by every other — so they are
// refused rather than written.
const MODEL_KEY =
  /^(?:TIER_[A-Z]+_)?(?:LLM_PROVIDER|GROQ_API_KEY|GROQ_MODEL|OPENROUTER_API_KEY|OPENROUTER_MODEL|ANTHROPIC_API_KEY|ANTHROPIC_MODEL|OLLAMA_MODEL|OLLAMA_HOST)$/

function isModelKey(key) {
  return MODEL_KEY.test(key)
}

// Where a setting the daemon has not sorted into its own group goes. It moves to
// the right one the next time the daemon or the terminal writes the file.
const TABLE = '[other]'

// Change these settings where they are kept, leaving every other line as it is.
// An empty value removes one, so its default applies again.
function writeSettings(requested) {
  const refused = Object.keys(requested).filter(isModelKey)
  if (refused.length) {
    console.warn(
      `[settings] not writing ${refused.join(', ')} — models are set up in Settings → Models`,
    )
  }
  const left = new Map(
    Object.entries(requested)
      .filter(([key]) => !isModelKey(key))
      .map(([key, value]) => [key, String(value ?? '')]),
  )
  const toml = fs.existsSync(tomlPath()) || !fs.existsSync(envPath())
  const file = toml ? tomlPath() : envPath()
  const written = (key, value) =>
    toml
      ? `${key} = ${JSON.stringify(value)}`
      : `${key}=${/[\s#"'\\]/.test(value) ? JSON.stringify(value) : value}`

  const kept = []
  for (const line of linesOf(file)) {
    const key = line.match(SETTING)?.[1]
    if (!key || !left.has(key)) {
      kept.push(line)
      continue
    }
    const value = left.get(key)
    left.delete(key)
    if (value !== '') kept.push(written(key, value))
  }
  const added = [...left].filter(([, value]) => value !== '').map((pair) => written(...pair))
  if (added.length && toml) {
    if (!kept.length) kept.push('version = 1', '')
    const table = kept.findIndex((line) => line.trim() === TABLE)
    if (table >= 0) kept.splice(table + 1, 0, ...added)
    else kept.push(...(kept.at(-1) === '' ? [] : ['']), TABLE, ...added, '')
  } else if (added.length) {
    if (kept.at(-1) === '') kept.pop()
    kept.push(...added, '')
  }

  if (!kept.length) return
  fs.mkdirSync(path.dirname(file), { recursive: true })
  // Followed when it is a link, so a linked .env stays one. Keys can be in here.
  const target = fs.existsSync(file) ? fs.realpathSync(file) : file
  const tmp = `${target}.tmp`
  fs.writeFileSync(tmp, kept.join('\n'), { encoding: 'utf8', mode: 0o600 })
  fs.renameSync(tmp, target)
}

module.exports = { readSettings, writeSettings, isModelKey }
