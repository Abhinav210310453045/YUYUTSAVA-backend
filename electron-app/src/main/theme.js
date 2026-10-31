// The colour pair, on the main-process side. The renderer owns the choice; this
// keeps a copy so a window can open in the right colour before its page loads,
// and passes a change on to the other windows.
//
// It has its own file in userData, not the settings store: settings.js is the
// `.env` the daemon gets in its environment, and a theme has no business there.
const { app, BrowserWindow } = require('electron')
const fs = require('fs')
const path = require('path')

const DEFAULT = { ground: '#000000', ink: '#ffffff' }
const HEX = /^#[0-9a-f]{6}$/i

const isPair = (pair) => HEX.test(pair?.ground) && HEX.test(pair?.ink)

function parseTheme(text) {
  try {
    const pair = JSON.parse(text)
    return isPair(pair) ? pair : DEFAULT
  } catch {
    return DEFAULT
  }
}

const themeFile = () => path.join(app.getPath('userData'), 'ui-theme.json')

function readTheme() {
  try {
    return parseTheme(fs.readFileSync(themeFile(), 'utf8'))
  } catch {
    return DEFAULT
  }
}

// Only the main window repaints: the overlay is transparent and must paint nothing
// behind its card, so it hears about the change through its page instead.
function setTheme(pair, sender, mainWindow) {
  if (!isPair(pair)) return
  fs.writeFileSync(themeFile(), JSON.stringify(pair))
  if (!mainWindow.isDestroyed()) mainWindow.setBackgroundColor(pair.ground)
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed() && win.webContents !== sender) {
      win.webContents.send('theme:changed', pair)
    }
  }
}

module.exports = { DEFAULT, parseTheme, readTheme, setTheme }
