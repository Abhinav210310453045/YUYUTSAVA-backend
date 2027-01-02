import fs from 'fs'
import os from 'os'
import path from 'path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRequire } from 'module'

const require = createRequire(import.meta.url)
const { readSettings, writeSettings, isModelKey } = require('./settings.js')

let home
beforeEach(() => {
  home = fs.mkdtempSync(path.join(os.tmpdir(), 'yy-settings-'))
  vi.stubEnv('YUYUTSAVA_HOME', home)
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})
afterEach(() => {
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
  fs.rmSync(home, { recursive: true, force: true })
})

describe('what the Settings panel writes', () => {
  it('takes ordinary settings', () => {
    writeSettings({ YUYUTSAVA_DAEMON_PORT: '7700' })
    expect(readSettings().YUYUTSAVA_DAEMON_PORT).toBe('7700')
  })

  it('refuses model settings — they live in models.toml', () => {
    writeSettings({
      LLM_PROVIDER: 'groq',
      GROQ_API_KEY: 'gsk-1',
      TIER_LIGHT_LLM_PROVIDER: 'ollama',
      YUYUTSAVA_HEARTBEAT_SEC: '10',
    })
    const written = readSettings()
    expect(written.LLM_PROVIDER).toBeUndefined()
    expect(written.GROQ_API_KEY).toBeUndefined()
    expect(written.TIER_LIGHT_LLM_PROVIDER).toBeUndefined()
    expect(written.YUYUTSAVA_HEARTBEAT_SEC).toBe('10')
    expect(console.warn).toHaveBeenCalled()
  })

  it('leaves the embedder its own provider', () => {
    expect(isModelKey('EMBED_LLM_PROVIDER')).toBe(false)
  })
})

const inHome = (name) => path.join(home, name)
const read = (name) => fs.readFileSync(inHome(name), 'utf8')

describe('the file settings are kept in', () => {
  it('is settings.toml for someone new, and never a .env', () => {
    expect(readSettings()).toEqual({})
    expect(fs.readdirSync(home)).toEqual([])
    writeSettings({ TAVILY_API_KEY: 'tvly-1' })
    expect(fs.readdirSync(home)).toEqual(['settings.toml'])
    expect(read('settings.toml')).toBe('version = 1\n\n[other]\nTAVILY_API_KEY = "tvly-1"\n')
  })

  it('stays the .env for someone who only has one', () => {
    fs.writeFileSync(inHome('.env'), '# mine\nEXA_API_KEY=e # why\nWAKE_WORDS=a\n')
    writeSettings({ WAKE_WORDS: 'hey there', TAVILY_API_KEY: 't' })
    expect(read('.env')).toBe(
      '# mine\nEXA_API_KEY=e # why\nWAKE_WORDS="hey there"\nTAVILY_API_KEY=t\n',
    )
    expect(readSettings()).toEqual({
      EXA_API_KEY: 'e',
      WAKE_WORDS: 'hey there',
      TAVILY_API_KEY: 't',
    })
    expect(fs.existsSync(inHome('settings.toml'))).toBe(false)
  })

  it('is settings.toml when there are both, whose values also win', () => {
    fs.writeFileSync(inHome('.env'), 'TAVILY_API_KEY=old\nEXA_API_KEY=e\n')
    fs.writeFileSync(inHome('settings.toml'), 'version = 1\n\n[search]\nTAVILY_API_KEY = "new"\n')
    expect(readSettings()).toEqual({ TAVILY_API_KEY: 'new', EXA_API_KEY: 'e' })
    writeSettings({ TAVILY_API_KEY: 'newer' })
    expect(readSettings().TAVILY_API_KEY).toBe('newer')
    expect(read('.env')).toContain('TAVILY_API_KEY=old')
  })
})

describe('settings.toml', () => {
  const START =
    '# hand-written\nversion = 1\n\n[search]\nTAVILY_API_KEY = "t" # mine\n\n[other]\nA = "1"\n'
  beforeEach(() => fs.writeFileSync(inHome('settings.toml'), START))

  it('keeps every line it was not asked to change', () => {
    writeSettings({ A: '2', B: '3' })
    expect(read('settings.toml')).toBe(START.replace('A = "1"', 'B = "3"\nA = "2"'))
  })

  it('loses a setting that is emptied', () => {
    writeSettings({ TAVILY_API_KEY: '' })
    expect(readSettings()).toEqual({ A: '1' })
  })

  it('brings any text back as it was', () => {
    const odd = 'a "quoted" \\ path # not a comment\ttab é'
    writeSettings({ A: odd })
    expect(readSettings().A).toBe(odd)
  })

  it('is readable by its owner only', () => {
    writeSettings({ A: '2' })
    if (process.platform !== 'win32') {
      expect(fs.statSync(inHome('settings.toml')).mode & 0o777).toBe(0o600)
    }
  })
})
