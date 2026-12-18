import mermaid from 'mermaid'
import { jsonToMermaid } from './jsonToMermaid.js'
import { restoreSvgLabels } from './restoreSvgLabels.js'
import { postProcessMermaidSvg } from './postProcessDiagram.js'
import { sanitizeSvg } from './sanitizeSvg.js'

// SPEC-08: 500 unique devices, 500 expanded edges, 100 locations, 500
// code points per label. Escaped ASCII is at most 5 UTF-16 units (#123;);
// unescaped astral characters need 2. A mufta adds at most № and <br/> (6).
// Definitions are emitted once. Each location may mention all 500 devices
// again, but only as IDs (<= node_499). Bounds include indentation/newlines:
// 64 per definition/edge, 16 per membership, 128 per cluster, 2048 header.
export const MERMAID_TEXT_BUDGET =
  500 * (500 * 5 + 6 + 64) +
  100 * 500 * 16 +
  100 * (500 * 5 + 128) +
  500 * (500 * 5 + 64) + 2048

export function configureMermaid() {
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: 'strict',
    maxTextSize: MERMAID_TEXT_BUDGET,
    maxEdges: 500,
    htmlLabels: false,
    theme: 'default',
    flowchart: {
      useMaxWidth: false, htmlLabels: false, curve: 'basis',
      nodeSpacing: 120, rankSpacing: 55, padding: 12,
      subGraphTitleMargin: { top: 0, bottom: 2 }, subGraphTitlePadding: 0,
    },
  })
}

// Fail closed on Mermaid's successful-Promise warning/error diagrams. Validate
// topology IDs rather than matching warning text (which can be a valid label).
export function assertTopologySvg(svg, shapes) {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
  const nodes = [...doc.querySelectorAll('g.node')]
  const actual = new Set(nodes.map((node) => /(?:^|-)flowchart-(node_\d+)-\d+$/.exec(node.id)?.[1]))
  const expected = Object.keys(shapes)
  if (doc.querySelector('parsererror,.error-icon,.error-text') || !expected.length ||
      nodes.length !== expected.length || actual.size !== expected.length ||
      expected.some((id) => !actual.has(id))) {
    throw new Error('Mermaid не построил ожидаемые устройства схемы; экспорт недоступен.')
  }
}

export async function renderDiagram(schema, direction, id) {
  const { code, shapes } = jsonToMermaid(schema, direction)
  if (code.length > MERMAID_TEXT_BUDGET) throw new Error('Превышен безопасный бюджет текста Mermaid.')
  configureMermaid()
  const { svg } = await mermaid.render(id, code)
  assertTopologySvg(svg, shapes)
  const finalSvg = sanitizeSvg(postProcessMermaidSvg(restoreSvgLabels(svg), { shapes }))
  assertTopologySvg(finalSvg, shapes)
  return finalSvg
}
