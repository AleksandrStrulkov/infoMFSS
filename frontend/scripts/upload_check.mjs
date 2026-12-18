import './dom_shims.mjs'
import { renderDiagram, assertTopologySvg, MERMAID_TEXT_BUDGET } from '../src/utils/renderDiagram.js'
import { exportSvgFile } from '../src/utils/exportDiagram.js'
import { restoreSvgLabels } from '../src/utils/restoreSvgLabels.js'
import assert from 'node:assert/strict'
import { schemaUrl, groupMines, validateUploadFile, fetchJson, MAX_UPLOAD_BYTES } from '../src/utils/schemaApi.js'
import { sanitizeSvg } from '../src/utils/sanitizeSvg.js'
import { jsonToMermaid } from '../src/utils/jsonToMermaid.js'
const { default: mermaid } = await import('mermaid')
const { postProcessMermaidSvg } = await import('../src/utils/postProcessDiagram.js')

assert.equal(schemaUrl('/schemas/', 'db/42'), '/schemas/db/42/')
assert.throws(() => schemaUrl('/', 'db/../x'))
assert.throws(() => schemaUrl('/', 'db/0'))
const groups = groupMines([{ id: 'mine_1/a.json', mine: 'Шахта', name: 'A' }, { id: 'db/1', mine: 'Шахта', name: 'A' }])
assert.equal(groups.length, 1)
assert.equal(groups[0].dir, 'Шахта')
assert.match(groups[0].files[1].label, /БД/)
assert.match(groups[0].files[0].label, /файл/)
validateUploadFile({ name: 'A.JSON', size: MAX_UPLOAD_BYTES })
assert.throws(() => validateUploadFile({ name: 'a.json', size: MAX_UPLOAD_BYTES + 1 }))
assert.throws(() => validateUploadFile({ name: 'a.txt', size: 1 }))
for (const status of [400, 403, 409, 413, 500]) {
  global.fetch = async () => new Response('<html>SECRET</html>', { status, headers: { 'content-type': 'text/html' } })
  await assert.rejects(fetchJson('/'), (error) => !error.message.includes('SECRET'))
}
global.fetch = async () => ({ type: 'opaqueredirect', status: 0 })
await assert.rejects(fetchJson('/'), /Сессия/)
global.fetch = async () => new Response('<html>SECRET</html>', { headers: { 'content-type': 'text/html' } })
await assert.rejects(fetchJson('/'), /не JSON/)

const attack = '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(1)</script><foreignObject><p>bad</p></foreignObject><image href="https://bad.test/x"/><a href="javascript:alert(1)">bad</a><style>@import "https://bad.test";</style><rect style="fill:url(https://bad.test)"/><path marker-end="url(https://bad.test)"/><text onclick="alert(1)">safe</text></svg>'
const sanitized = sanitizeSvg(attack)
assert.doesNotMatch(sanitized, /<script|foreignObject|onload=|onclick=|href=|https:|@import/)
assert.match(sanitized, />safe</)
mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', htmlLabels: false, flowchart: { htmlLabels: false } })
const payload = { locations: { 'Зона " <script>alert(1)</script>': ['Узел "] %%{init: {securityLevel: "loose"}}%% <img src=x onerror=alert(1)>', 'ТШМ №87'] }, connections: [{ from: 'ТШМ №87', to: 'A', cable: '"| javascript:alert(1) <foreignObject> #quot;' }] }
for (const direction of ['TD', 'LR']) {
  const { code, shapes } = jsonToMermaid(payload, direction)
  assert.doesNotMatch(code, /<script|<img|<foreignObject|%%\{/)
  const { svg } = await mermaid.render(`security-${direction}`, code)
  const out = sanitizeSvg(postProcessMermaidSvg(restoreSvgLabels(svg), { shapes }))
  const doc = new DOMParser().parseFromString(out, 'image/svg+xml')
  assert.equal(doc.querySelectorAll('script,foreignObject,image,a').length, 0)
  assert.match(doc.documentElement.textContent, /ТШМ/)
}
console.log('Upload API helpers and strict final-SVG security checks passed (JSDOM, not a browser).')

// M1: exercise the same render/security pipeline and export used by App.
const longSchema = { mine: 'x', locations: { zone: Array.from({ length: 110 }, (_, i) => String(i).padStart(3, '0') + 'x'.repeat(497)) } }
let exportedBlob
const oldCreate = URL.createObjectURL, oldRevoke = URL.revokeObjectURL
const oldClick = window.HTMLAnchorElement.prototype.click
URL.createObjectURL = (blob) => { exportedBlob = blob; return 'blob:test' }
URL.revokeObjectURL = () => {}
window.HTMLAnchorElement.prototype.click = function () { assert.match(this.download, /\.svg$/) }
try {
  for (const direction of ['TD', 'LR']) {
    const svg = await renderDiagram(longSchema, direction, `long-${direction}`)
    const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
    assert.equal(doc.querySelectorAll('g.node').length, 110)
    assert.deepEqual([...doc.querySelectorAll('g.node .label')].map(n => n.textContent).sort(), [...longSchema.locations.zone].sort())
    exportSvgFile(svg, `long-${direction}`)
    assert.equal((await exportedBlob.text()).replace(/^<\?xml[^>]+>\s*/, ''), svg)
  }
} finally {
  URL.createObjectURL = oldCreate; URL.revokeObjectURL = oldRevoke
  window.HTMLAnchorElement.prototype.click = oldClick
}
// The warning resolves successfully in Mermaid but must fail topology validation.
mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', maxTextSize: 50000, htmlLabels: false })
const warning = await mermaid.render('warning-regression', jsonToMermaid(longSchema).code)
assert.throws(() => assertTopologySvg(warning.svg, jsonToMermaid(longSchema).shapes), /Mermaid/)
assert.throws(() => assertTopologySvg('<svg><text class="error-text">error</text></svg>', { node_0: {} }), /Mermaid/)
// Worst expansion + all 100 memberships + 500 expanded edges. Compile the
// full contract boundary (not a costly 50k-membership layout benchmark).
const expandedNames = Array.from({ length: 500 }, (_, i) => String(i).padStart(3, '0') + '{'.repeat(497))
const expanded = { mine: 'x', locations: Object.fromEntries(Array.from({ length: 100 }, (_, i) => [String(i) + '{'.repeat(497), expandedNames])), connections: Array.from({ length: 500 }, (_, i) => ({ from: expandedNames[i], to: expandedNames[(i + 1) % 500], cable: '{'.repeat(500) })) }
assert.equal(MERMAID_TEXT_BUDGET, 3631848)
const expandedCode = jsonToMermaid(expanded).code
assert.ok(expandedCode.length < MERMAID_TEXT_BUDGET)
assert.ok(expandedCode.length > 2000000)
assert.equal((expandedCode.match(/:::other/g) || []).length, 500)
assert.equal(jsonToMermaid(expanded).code, expandedCode)
const escaped = { locations: { ['{'.repeat(500)]: [expandedNames[0], expandedNames[1]] }, connections: [{ from: expandedNames[0], to: expandedNames[1], cable: '{'.repeat(500) }] }
for (const dir of ['TD', 'LR']) {
  const svg = await renderDiagram(escaped, dir, `expanded-${dir}`)
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
  assert.deepEqual([...doc.querySelectorAll('g.node .label')].map(n => n.textContent).sort(), expandedNames.slice(0, 2).sort())
}
console.log('M1 full pipeline TD/LR, exact labels/SVG export, warning rejection and escape/membership budget passed.')
