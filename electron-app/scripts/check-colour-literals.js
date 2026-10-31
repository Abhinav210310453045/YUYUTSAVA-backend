// Colours come from the tokens in styles/theme.css, which mix a theme's two
// colours. A literal in a component would stay put when the theme changes, so
// these counts only fall: each file listed in colour-literals-baseline.json must
// hold exactly its number, and every other file must hold none. Taking a literal
// out means lowering the file's number in the same change, so it can't creep back.
//
// A literal that is content and not chrome can stay, with `colour-ok: <why>` in a
// comment on its line.
const fs = require('fs')
const path = require('path')

const root = path.join(__dirname, '..')
const BASELINE = path.join(root, 'colour-literals-baseline.json')
const SCAN = ['src/renderer', 'src/main/setup.html']
const EXTENSIONS = /\.(js|jsx|css|html)$/
// The places colours are meant to be named.
const OWNERS = ['src/renderer/styles/theme.css', 'src/renderer/theme/pairs.js']
const SKIP = /\.test\.|\/node_modules\/|\/public\//
// A scan that silently found nothing would pass everything.
const MIN_FILES = 150

const LITERALS = [
  /(?<![\w&/])#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b/gi,
  /\b(?:rgb|hsl)a?\(\s*\d/gi,
  /\b(?:color|background(?:-color|Color)?|fill|stroke|border(?:-color|Color)?)['"]?\s*[:=]\s*['"]?(?:red|green|blue|orange|yellow|purple|pink|white|black|gray|grey|cyan|magenta)\b/g,
]

function countLiterals(text) {
  const lines = text.split('\n').filter((line) => !line.includes('colour-ok:'))
  const code = lines
    .join('\n')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
  return LITERALS.reduce((n, pattern) => n + (code.match(pattern) || []).length, 0)
}

function walk(target, found = []) {
  if (fs.statSync(target).isFile()) {
    found.push(target)
    return found
  }
  for (const entry of fs.readdirSync(target)) walk(path.join(target, entry), found)
  return found
}

function main() {
  const baseline = JSON.parse(fs.readFileSync(BASELINE, 'utf8'))
  const files = SCAN.flatMap((target) => walk(path.join(root, target)))
    .map((file) => path.relative(root, file).split(path.sep).join('/'))
    .filter((file) => EXTENSIONS.test(file) && !SKIP.test(file) && !OWNERS.includes(file))

  const wrong = []
  if (files.length < MIN_FILES) wrong.push(`only ${files.length} files scanned`)
  for (const file of Object.keys(baseline)) {
    if (!files.includes(file)) wrong.push(`${file}: no longer exists, remove it from the baseline`)
  }
  for (const file of files) {
    const found = countLiterals(fs.readFileSync(path.join(root, file), 'utf8'))
    const allowed = baseline[file] || 0
    if (found > allowed) wrong.push(`${file}: ${found} colour literals, allowed ${allowed}`)
    else if (found < allowed) wrong.push(`${file}: down to ${found}, lower its baseline`)
  }

  if (wrong.length) {
    console.error('Colour literals:\n  ' + wrong.join('\n  '))
    process.exit(1)
  }
}

if (require.main === module) main()

module.exports = { countLiterals }
