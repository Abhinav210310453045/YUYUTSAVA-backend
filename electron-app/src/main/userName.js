// The name to greet someone by: the first word of their full name on this
// computer, or a tidied-up account name when there isn't one.
const { execFile } = require('child_process')
const os = require('os')

const LOOKUPS = {
  darwin: ['id', ['-F']],
  linux: ['getent', ['passwd', os.userInfo().username]],
  win32: [
    'powershell',
    ['-NoProfile', '-Command', '([adsi]"WinNT://$env:USERDOMAIN/$env:USERNAME,user").FullName'],
  ],
}

function fromFullName(full) {
  return String(full || '')
    .trim()
    .split(/\s+/)[0]
}

// `abhinav0087` → `Abhinav`. A login like this is all some machines have.
function fromAccount(account) {
  const letters = String(account || '').match(/[a-z]+/i)?.[0] || ''
  return letters ? letters[0].toUpperCase() + letters.slice(1).toLowerCase() : ''
}

function parseFullName(platform, output) {
  // getent prints `name:x:uid:gid:Full Name,,,:home:shell`.
  const text = platform === 'linux' ? (output.split(':')[4] || '').split(',')[0] : output
  return fromFullName(text)
}

function userName() {
  const account = os.userInfo().username
  const lookup = LOOKUPS[process.platform]
  if (!lookup) return Promise.resolve(fromAccount(account))
  return new Promise((resolve) => {
    execFile(lookup[0], lookup[1], { timeout: 3000 }, (err, stdout) => {
      const name = err ? '' : parseFullName(process.platform, String(stdout))
      resolve(name || fromAccount(account))
    })
  })
}

module.exports = { fromAccount, parseFullName, userName }
