/**
 * Look at the running app: screenshots and page scripts over the DevTools port.
 *
 * Start Electron with --remote-debugging-port=9333 (or set CDP_PORT), then:
 *   node scripts/ui-capture.js shot out.png [1440x900]
 *   node scripts/ui-capture.js eval "document.title"
 *   node scripts/ui-capture.js type "hello" && node scripts/ui-capture.js key Enter
 *
 * Needs Node 22+ for the built-in WebSocket. It only ever attaches to a window
 * that is already open, and undoes what it changes before it detaches: the
 * window can be on someone's screen while this runs.
 */
const fs = require('fs')

const PORT = process.env.CDP_PORT || 9333

// CSS transitions would be caught halfway. Applied for the shot, then removed.
const FREEZE = `*,*::before,*::after{transition:none!important;animation:none!important}`

async function mainWindow() {
  const res = await fetch(`http://127.0.0.1:${PORT}/json/list`)
  const pages = (await res.json()).filter((t) => t.type === 'page')
  const main = pages.find((t) => !t.url.includes('overlay') && !t.url.startsWith('devtools:'))
  if (!main) throw new Error(`no app window on port ${PORT}: ${JSON.stringify(pages)}`)
  return main
}

function attach(url) {
  const ws = new WebSocket(url)
  const pending = new Map()
  let id = 0
  ws.addEventListener('message', (e) => {
    const { id: replyTo, result, error } = JSON.parse(e.data)
    const waiter = pending.get(replyTo)
    if (!waiter) return
    pending.delete(replyTo)
    if (error) waiter.reject(new Error(error.message))
    else waiter.resolve(result)
  })
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      pending.set(++id, { resolve, reject })
      ws.send(JSON.stringify({ id, method, params }))
    })
  return new Promise((resolve, reject) => {
    ws.addEventListener('open', () => resolve({ send, close: () => ws.close() }))
    ws.addEventListener('error', () => reject(new Error(`could not attach to ${url}`)))
  })
}

async function evaluate(cdp, expression) {
  const { result, exceptionDetails } = await cdp.send('Runtime.evaluate', {
    expression,
    awaitPromise: true,
    returnByValue: true,
  })
  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || 'script failed')
  return result.value
}

async function shot(cdp, file, size) {
  const [width, height] = (size || '').split('x').map(Number)
  // An unfocused window paints its inactive state; a capture should not.
  await cdp.send('Emulation.setFocusEmulationEnabled', { enabled: true })
  if (width && height) {
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 2,
      mobile: false,
    })
  }
  const add = `(() => { const s = document.createElement('style'); s.id = 'ui-capture'
    s.textContent = ${JSON.stringify(FREEZE)}; document.head.append(s) })()`
  await evaluate(cdp, add)
  try {
    const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' })
    fs.writeFileSync(file, Buffer.from(data, 'base64'))
  } finally {
    await evaluate(cdp, `document.getElementById('ui-capture')?.remove()`)
    if (width && height) await cdp.send('Emulation.clearDeviceMetricsOverride')
    await cdp.send('Emulation.setFocusEmulationEnabled', { enabled: false })
  }
}

async function main() {
  const [command, arg, extra] = process.argv.slice(2)
  const cdp = await attach((await mainWindow()).webSocketDebuggerUrl)
  try {
    if (command === 'shot') await shot(cdp, arg, extra)
    else if (command === 'eval') console.log(JSON.stringify(await evaluate(cdp, arg), null, 2))
    else if (command === 'type') await cdp.send('Input.insertText', { text: arg })
    else if (command === 'key') {
      for (const type of ['keyDown', 'keyUp']) {
        await cdp.send('Input.dispatchKeyEvent', { type, key: arg, code: arg, text: '\r' })
      }
    } else throw new Error('usage: ui-capture.js shot|eval|type|key <arg> [WxH]')
  } finally {
    cdp.close()
  }
}

main().catch((err) => {
  console.error(err.message)
  process.exit(1)
})
