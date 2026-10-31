import fs from 'fs'
import os from 'os'
import path from 'path'
import { describe, expect, it } from 'vitest'
import { createRequire } from 'module'

const require = createRequire(import.meta.url)
const { backendPaths, envPython } = require('./backendPaths.js')
const { findAndReadConfig } = require('read-config-file')

const root = path.join(path.sep, 'app', 'resources', 'backend')
const userData = path.join(path.sep, 'home', 'me', 'data')

describe('backendPaths', () => {
  it('leaves a dev checkout writing beside its source', () => {
    const paths = backendPaths({ packaged: false, root, userData })
    expect(paths.envDir).toBe(path.join(root, '.venv'))
    expect(paths.workspace).toBe(root)
    expect(paths.cwd).toBe(root)
    expect(paths.env).toEqual({})
  })

  it('keeps every write of a packaged app out of the installed app', () => {
    const paths = backendPaths({ packaged: true, root, userData })
    const written = [paths.envDir, paths.workspace, paths.cwd, ...Object.values(paths.env)]
    expect(written.length).toBeGreaterThan(3)
    for (const place of written) {
      expect(place.startsWith(userData)).toBe(true)
      expect(place.startsWith(root)).toBe(false)
    }
  })

  it('tells uv and the setup check about the same folder', () => {
    const paths = backendPaths({ packaged: true, root, userData })
    expect(paths.env.UV_PROJECT_ENVIRONMENT).toBe(paths.envDir)
    expect(envPython(paths.envDir, 'linux').startsWith(paths.envDir)).toBe(true)
  })

  it('finds python where each platform puts it', () => {
    expect(envPython('env', 'darwin')).toBe(path.join('env', 'bin', 'python'))
    expect(envPython('env', 'win32')).toBe(path.join('env', 'Scripts', 'python.exe'))
  })
})

// electron-builder takes the config from a fixed list of names and says nothing
// when none matches: a wrong name builds an app with no backend inside it. This
// is its own lookup, so a rename or an upgrade that changes the list fails here.
describe('electron-builder config', () => {
  const lookup = (projectDir) =>
    findAndReadConfig({ configFilename: 'electron-builder', packageKey: 'build', projectDir })

  it('is found, and ships the backend', async () => {
    const found = await lookup(path.resolve(__dirname, '..', '..'))
    expect(found?.result.appId).toBe('com.yuyutsava.terminal')
    expect(found?.result.productName).toBe('YUYUTSAVA')
    const shipped = found?.result.extraResources[0]
    expect(shipped.to).toBe('backend')
    expect(shipped.filter).toEqual(
      expect.arrayContaining(['yuyutsava/**', 'pyproject.toml', 'uv.lock', '.python-version']),
    )
  })

  it('leaves out what this checkout has compiled', async () => {
    const found = await lookup(path.resolve(__dirname, '..', '..'))
    expect(found?.result.extraResources[0].filter).toEqual(
      expect.arrayContaining(['!**/__pycache__/**', '!**/*.pyc']),
    )
  })

  it('finds nothing in a folder with no config, so the check above can fail', async () => {
    const empty = fs.mkdtempSync(path.join(os.tmpdir(), 'yy-builder-'))
    try {
      expect(await lookup(empty)).toBeNull()
    } finally {
      fs.rmSync(empty, { recursive: true })
    }
  })

  it('ignores the old file name, which is what shipped an app with no backend', async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'yy-builder-'))
    try {
      fs.writeFileSync(path.join(dir, 'electron-builder.config.js'), 'module.exports = {}')
      expect(await lookup(dir)).toBeNull()
    } finally {
      fs.rmSync(dir, { recursive: true })
    }
  })
})
