import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import http from 'node:http'
import { chromium } from '@playwright/test'

// Each scenario gets an isolated page, real production modules and mocked HTTP only.
async function mockPage(browser, base, catalog, payloads, options = {}) {
  const page = await browser.newPage({ acceptDownloads: true })
  page.setDefaultTimeout(30_000)
  const errors = [], dialogs = [], externalRequests = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('dialog', async (dialog) => { dialogs.push(dialog.message()); await dialog.dismiss() })
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== base) {
      externalRequests.push(url.href)
      return route.abort()
    }
    if (url.pathname === '/power-circuit/') {
      return route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><link rel="stylesheet" href="/static/power-circuit/app.css"></head><body><div id="root" data-can-upload="${options.canUpload ?? false}" data-schemas-url="/power-circuit/schemas/" data-upload-url="/power-circuit/schemas/upload/" data-csrf-token="masked-test-token"></div><script type="module" src="/static/power-circuit/app.js"></script></body></html>` })
    }
    if (url.pathname === '/power-circuit/schemas/') return route.fulfill({ json: { schemas: catalog } })
    if (url.pathname.startsWith('/power-circuit/schemas/')) {
      assert.equal(route.request().method(), 'GET', 'view-only scenarios must never POST')
      const id = decodeURIComponent(url.pathname.slice('/power-circuit/schemas/'.length, -1))
      assert.ok(Object.hasOwn(payloads, id), `unexpected schema ${id}`)
      await options.beforeRead?.(id)
      return route.fulfill({ json: payloads[id] })
    }
    return route.continue()
  })
  return { page, errors, dialogs, externalRequests }
}

function assertClean(scenario) {
  assert.deepEqual(scenario.errors, [], 'uncaught browser errors')
  assert.deepEqual(scenario.dialogs, [], 'script execution / unexpected export alerts')
  assert.deepEqual(scenario.externalRequests, [], 'external resources/navigation attempted')
}

async function downloadExport(page, label) {
  await page.getByRole('button', { name: 'Экспорт ▾', exact: true }).click()
  const pending = page.waitForEvent('download')
  await page.getByRole('button', { name: label, exact: true }).click()
  const download = await pending
  assert.equal(await download.failure(), null)
  return { filename: download.suggestedFilename(), text: await fs.readFile(await download.path(), 'utf8') }
}

async function assertSelectedExports(page, entry, payload) {
  assert.equal(await page.locator('select').nth(1).inputValue(), entry.id)
  const svg = await downloadExport(page, 'SVG (вектор)')
  const json = await downloadExport(page, 'JSON (исходник)')
  // Browser filename sanitization is platform-dependent for malicious names; benign
  // A/B and M1 cases below deliberately require exact names (not just extensions).
  if (![...entry.mine + entry.name].some((character) => '<>:"/\\|?*'.includes(character))) {
    assert.equal(svg.filename, `${entry.mine}-${entry.name}.svg`)
    assert.equal(json.filename, `${entry.mine}-${entry.name}.json`)
  }
  assert.deepEqual(JSON.parse(json.text), payload)
  const shown = await page.locator('.schema-svg svg').evaluate((node) => new XMLSerializer().serializeToString(node))
  assert.equal(svg.text.replace(/^<\?xml[^>]+>\s*/, ''), shown)
  return svg.text
}

async function waitForLabel(page, label) {
  await page.waitForFunction((expected) => [...document.querySelectorAll('.schema-svg svg text')]
    .some((node) => node.textContent === expected), label)
}

async function settleBrowser(page) {
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
}

async function checkSelectionRaces(browser, base) {
  const a = { id: 'db/101', mine: 'Race mine', name: 'Schema A' }
  const b = { id: 'db/102', mine: 'Race mine', name: 'Schema B' }
  const markerA = 'RACE_A_UNIQUE', markerB = 'RACE_B_UNIQUE'
  const dataA = { mine: a.mine, locations: { 'A zone': [markerA] } }
  const dataB = { mine: b.mine, locations: { 'B zone': [markerB] } }
  for (const phase of ['GET', 'render']) {
    let releaseRead, readStarted
    const readGate = new Promise((resolve) => { releaseRead = resolve })
    const started = new Promise((resolve) => { readStarted = resolve })
    const scenario = await mockPage(browser, base, [a, b], { [a.id]: dataA, [b.id]: dataB }, {
      beforeRead: async (id) => {
        if (phase === 'GET' && id === a.id) { readStarted(); await readGate }
      },
    })
    const { page } = scenario
    try {
      await page.addInitScript(({ phase, markerA }) => {
        window.__race = { waiting: false, released: false, decoded: false, stale: [], watch: false }
        const state = window.__race
        new MutationObserver(() => {
          if (state.watch && document.querySelector('.schema-svg')?.textContent.includes(markerA)) state.stale.push('A')
        }).observe(document, { childList: true, subtree: true, characterData: true })
        if (phase === 'GET') {
          const nativeFetch = window.fetch.bind(window)
          window.fetch = async (input, init) => {
            const isA = String(input).endsWith('/db/101/')
            // Model a response that cannot be cancelled: requestId guards must still win.
            const response = await nativeFetch(input, isA ? { ...init, signal: undefined } : init)
            if (isA) {
              const json = response.json.bind(response)
              response.json = async () => { const result = await json(); state.decoded = true; return result }
            }
            return response
          }
        } else {
          // Delay the real Mermaid SVG Promise continuation, not a fake render result.
          // No bundle rewriting, private React access, or production test hooks.
          const nativeThen = Promise.prototype.then
          let held = false
          Promise.prototype.then = function (fulfilled, rejected) {
            return nativeThen.call(this, typeof fulfilled !== 'function' ? fulfilled : function (value) {
              if (!held && value && typeof value.svg === 'string' && value.svg.includes(markerA)) {
                held = true
                state.waiting = true
                return new Promise((resolve) => {
                  state.release = () => { state.released = true; resolve(value) }
                }).then(fulfilled)
              }
              return fulfilled(value)
            }, rejected)
          }
        }
      }, { phase, markerA })
      await page.goto(base + '/power-circuit/')
      assert.equal(await page.locator('input[type=file]').count(), 0)
      assert.equal(await page.getByRole('button', { name: 'Загрузить JSON', exact: true }).count(), 0)
      if (phase === 'GET') await started
      else await page.waitForFunction(() => window.__race.waiting)
      await page.locator('select').nth(1).selectOption(b.id)
      await page.evaluate(() => { window.__race.watch = true })
      assert.ok(!(await page.locator('.schema-svg').textContent() || '').includes(markerA), 'old diagram cleared on selection')
      if (phase === 'GET') {
        await waitForLabel(page, markerB)
        await assertSelectedExports(page, b, dataB)
        releaseRead()
        await page.waitForFunction(() => window.__race.decoded)
      } else {
        await page.evaluate(() => window.__race.release())
        await page.waitForFunction(() => window.__race.released)
      }
      await waitForLabel(page, markerB)
      await settleBrowser(page)
      assert.deepEqual(await page.evaluate(() => window.__race.stale), [], `${phase}: late A entered selected B DOM`)
      const exported = await assertSelectedExports(page, b, dataB)
      assert.ok(exported.includes(markerB))
      assert.ok(!exported.includes(markerA))
      assertClean(scenario)
    } finally {
      releaseRead()
      await page.close()
    }
  }
}

async function svgTextSnapshot(page, source) {
  return page.evaluate((source) => {
    const root = source ? new DOMParser().parseFromString(source, 'image/svg+xml') : document.querySelector('.schema-svg svg')
    return {
      // Postprocess cable wrapping uses sibling tspans without separating text
      // nodes. Reconstruct its visual line separators, preserving all characters.
      labels: [...root.querySelectorAll('text')].map((node) => node.closest('.edgeLabel') && [...node.children].some((child) => child.hasAttribute('dy'))
        ? [...node.children].map((child) => child.textContent).join(' ') : node.textContent),
      nodes: [...root.querySelectorAll('g.node')].map((node) => node.querySelector('text')?.textContent),
      active: root.querySelectorAll('script,foreignObject,image,a,iframe,object,embed').length,
      attributes: [...root.querySelectorAll('*')].flatMap((node) => [...node.attributes]
        .filter((attr) => /^on/i.test(attr.name) || /href$/i.test(attr.name)).map((attr) => attr.name)),
      parserErrors: root.querySelectorAll('parsererror').length,
    }
  }, source)
}

async function checkHostileText(browser, base) {
  const hostile = '"&quot;&#35;%%{init:{}}%%<img src=https://spec08.invalid/x onerror=window.pwned=1><script>window.pwned=1</script>javascript:window.pwned=1 data:text/html,test'
  const entry = { id: 'db/201', mine: `Mine ${hostile}`, name: `Name ${hostile}` }
  const location = `Location ${hostile}`, device = `Device ${hostile}`, cable = `Cable ${hostile}`
  const payload = { mine: entry.mine, locations: { [location]: [device, 'Safe destination'] }, connections: [{ from: device, to: 'Safe destination', cable }] }
  const scenario = await mockPage(browser, base, [entry], { [entry.id]: payload })
  const { page } = scenario
  try {
    await page.goto(base + '/power-circuit/')
    for (const direction of ['TD', 'LR']) {
      if (direction === 'LR') await page.getByRole('button', { name: /Ориентация:/ }).click()
      await waitForLabel(page, device)
      await page.waitForFunction((expected) => [...document.querySelectorAll('.schema-svg svg text')]
        .some((node) => ([...node.children].some((child) => child.hasAttribute('dy'))
          ? [...node.children].map((child) => child.textContent).join(' ') : node.textContent) === expected), cable)
      assert.equal(await page.locator('select').first().locator('option').textContent(), entry.mine)
      assert.equal(await page.locator('select').nth(1).locator('option').textContent(), `${entry.name}.json`)
      const exported = await assertSelectedExports(page, entry, payload)
      for (const source of [undefined, exported]) {
        const snapshot = await svgTextSnapshot(page, source)
        for (const text of [location, device, cable, 'Safe destination']) {
          assert.ok(snapshot.labels.includes(text), `${direction}: exact literal label lost: ${text}`)
        }
        assert.equal(snapshot.active, 0)
        assert.deepEqual(snapshot.attributes, [])
        assert.equal(snapshot.parserErrors, 0)
      }
      assert.equal(await page.evaluate(() => window.pwned), undefined)
      assert.equal(await page.locator('.toolbar script,.toolbar img,.toolbar iframe').count(), 0)
      assertClean(scenario)
    }
  } finally { await page.close() }
}

async function checkLongGraph(browser, base) {
  const entry = { id: 'db/301', mine: 'x', name: 'valid' }
  // Exact M1 reproducer: 110 unique labels, each 500 chars; no warning-SVG accepted.
  const devices = Array.from({ length: 110 }, (_, i) => String(i).padStart(3, '0') + 'x'.repeat(497))
  const payload = { mine: 'x', locations: { zone: devices } }
  const scenario = await mockPage(browser, base, [entry], { [entry.id]: payload })
  const { page } = scenario
  try {
    await page.goto(base + '/power-circuit/')
    for (const direction of ['TD', 'LR']) {
      if (direction === 'LR') await page.getByRole('button', { name: /Ориентация:/ }).click()
      await page.waitForFunction(() => document.querySelectorAll('.schema-svg svg g.node').length === 110, null, { timeout: 90_000 })
      const exported = await assertSelectedExports(page, entry, payload)
      for (const source of [undefined, exported]) {
        const snapshot = await svgTextSnapshot(page, source)
        assert.deepEqual(snapshot.nodes.sort(), [...devices].sort(), `${direction}: every real node and exact 500-char label`)
        assert.ok(snapshot.labels.includes('zone'))
        assert.ok(!snapshot.labels.some((label) => /maximum text size|exceeded/i.test(label)))
        assert.equal(snapshot.active, 0)
        assert.equal(snapshot.parserErrors, 0)
      }
      assertClean(scenario)
    }
  } finally { await page.close() }
}

// Real installed Edge/Chromium, production bundle, mocked Django HTTP APIs.
// This does NOT exercise Django authentication, database persistence or CSRF middleware.
const output = path.resolve(import.meta.dirname, '../../static/power-circuit')
const server = http.createServer(async (req, res) => {
  try {
    const filename = path.resolve(output, '.' + req.url.replace('/static/power-circuit', ''))
    if (!filename.startsWith(output + path.sep)) throw new Error('path')
    res.setHeader('Content-Type', filename.endsWith('.css') ? 'text/css' : 'text/javascript')
    res.end(await fs.readFile(filename))
  } catch { res.writeHead(404).end() }
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const base = `http://127.0.0.1:${server.address().port}`
let browser
try {
  browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || 'msedge', headless: true })
  const page = await browser.newPage({ acceptDownloads: true })
  let catalog = [{ id: 'mine_1/a.json', mine: 'Шахта', name: 'A' }, { id: 'db/2', mine: 'Шахта', name: 'A' }]
  const payload = { mine: 'Шахта', locations: { 'Зона': ['ТШМ №87', 'Узел " <script>window.pwned=1</script>'] }, connections: [{ from: 'ТШМ №87', to: 'A', cable: '<img src=x onerror=alert(1)> | %%{init: {}}%%' }] }
  let status = 201, failCatalog = false, failRead = false, posts = 0, uploadDelay = 0
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/power-circuit/', (route) => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><link rel="stylesheet" href="/static/power-circuit/app.css"></head><body><div id="root" data-can-upload="true" data-schemas-url="/power-circuit/schemas/" data-upload-url="/power-circuit/schemas/upload/" data-csrf-token="masked-test-token"></div><script type="module" src="/static/power-circuit/app.js"></script></body></html>` }))
  await page.route('**/power-circuit/schemas/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/upload/')) {
      posts++
      assert.equal(route.request().headers()['x-csrftoken'], 'masked-test-token')
      if (uploadDelay) await new Promise((resolve) => setTimeout(resolve, uploadDelay))
      if (status !== 201) return route.fulfill({ status, contentType: 'text/html', body: '<h1>SECRET SERVER HTML</h1>' })
      const saved = { id: 'db/42', mine: 'Шахта', name: 'Uploaded' }
      catalog = [...catalog.filter((entry) => entry.id !== saved.id), saved]
      return route.fulfill({ status: 201, json: { schema: saved } })
    }
    if (url.pathname === '/power-circuit/schemas/') {
      return failCatalog ? route.fulfill({ status: 500, body: 'bad' }) : route.fulfill({ json: { schemas: catalog } })
    }
    if (failRead && url.pathname.endsWith('/db/42/')) return route.fulfill({ status: 500, body: 'bad' })
    return route.fulfill({ json: payload })
  })
  await page.goto(base + '/power-circuit/')
  await page.locator('.schema-svg svg').waitFor()
  assert.equal(await page.locator('select').first().locator('option').count(), 1)
  assert.match(await page.locator('select').nth(1).innerText(), /БД/)
  const input = page.locator('input[type=file]')
  const file = { name: 'Uploaded.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(payload)) }
  for (const code of [400, 403, 409, 413, 500]) {
    status = code
    await input.setInputFiles(file)
    await page.getByRole('button', { name: 'Загрузить JSON', exact: true }).waitFor()
    await page.waitForFunction(() => document.querySelector('input[type=file]').value === '')
    assert.ok(await page.locator('.schema-svg svg').count())
    assert.doesNotMatch(await page.locator('[role=status]').innerText(), /SECRET/)
  }
  status = 201; uploadDelay = 150; failCatalog = true
  await input.setInputFiles(file)
  assert.equal(await page.getByRole('button', { name: 'Сохранение…' }).isDisabled(), true)
  await page.getByRole('button', { name: 'Повторить чтение' }).waitFor()
  const savedPosts = posts
  failCatalog = false; failRead = true
  await page.getByRole('button', { name: 'Повторить чтение' }).click()
  await page.getByText('Ошибка сервера (HTTP 500).', { exact: false }).last().waitFor()
  failRead = false
  await page.getByRole('button', { name: 'Повторить чтение' }).click()
  await page.locator('.schema-svg svg').waitFor()
  assert.equal(posts, savedPosts)
  assert.equal(await page.locator('select').nth(1).inputValue(), 'db/42')
  for (const direction of ['слева направо', 'сверху вниз']) {
    await page.getByRole('button', { name: /Ориентация:/ }).click()
    await page.getByRole('button', { name: `Ориентация: ${direction}` }).waitFor()
    await page.locator('.schema-svg svg').waitFor()
    assert.equal(await page.locator('.schema-svg script,.schema-svg foreignObject,.schema-svg image,.schema-svg a').count(), 0)
    assert.equal(await page.evaluate(() => window.pwned), undefined)
  }
  await page.getByRole('button', { name: 'Zoom +' }).click()
  await page.getByRole('button', { name: 'Reset', exact: true }).click()
  const safeDomSvg = await page.locator('.schema-svg svg').evaluate((svg) => new XMLSerializer().serializeToString(svg))
  for (const name of ['SVG (вектор)', 'PNG (2×)', 'PDF (альбом/книжный по размеру)', 'JSON (исходник)']) {
    await page.getByRole('button', { name: 'Экспорт ▾' }).click()
    const downloadPromise = page.waitForEvent('download')
    await page.getByRole('button', { name, exact: true }).click()
    const download = await downloadPromise
    const bytes = await fs.readFile(await download.path())
    assert.ok(bytes.length > 20)
    if (name.startsWith('SVG')) {
      assert.equal(bytes.toString().replace(/^<\?xml[^>]+>\s*/, ''), safeDomSvg)
      assert.doesNotMatch(bytes.toString(), /<script|<foreignObject| onload=| onclick=/)
    }
    if (name.startsWith('JSON')) assert.deepEqual(JSON.parse(bytes.toString()), payload)
  }
  catalog = []
  await page.reload()
  await page.getByText('Пока нет доступных схем.').waitFor()
  assert.equal(await page.getByRole('button', { name: 'Загрузить JSON', exact: true }).isEnabled(), true)
  await input.setInputFiles(file)
  await page.locator('.schema-svg svg').waitFor()
  assert.deepEqual(errors, [])
  await page.close()
  await checkSelectionRaces(browser, base)
  await checkHostileText(browser, base)
  await checkLongGraph(browser, base)
  console.log('Real Edge browser: upload/retry GET without POST, capability=false, distinct A/B delayed GET/render, exact hostile labels/no external activity, 110×500 labels TD/LR, selected SVG/JSON names/data and PNG/PDF passed. APIs mocked; not Django live integration.')
} finally {
  await browser?.close()
  await new Promise((resolve) => server.close(resolve))
}
