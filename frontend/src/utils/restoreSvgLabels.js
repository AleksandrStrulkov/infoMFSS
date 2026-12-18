// Decode exactly one encoding layer through text-node values, never HTML.
// Mermaid may split an entity across wrapping tspans. Scan each complete text
// stream and assign decoded characters to the node containing their start;
// keep tspan geometry and do not recursively decode entity-like user data.
export function restoreSvgLabels(svg) {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
  for (const text of doc.querySelectorAll('text')) {
    const walker = doc.createTreeWalker(text, 4)
    const nodes = []
    let node
    while ((node = walker.nextNode())) nodes.push(node)
    const source = nodes.map((item) => item.nodeValue).join('')
    const values = nodes.map(() => '')
    let index = 0, end = nodes[0]?.nodeValue.length || 0
    const append = (position, value) => {
      while (index < nodes.length - 1 && position >= end) {
        index++
        end += nodes[index].nodeValue.length
      }
      values[index] += value
    }
    const entities = /&#(\d+);/g
    let offset = 0, match
    while ((match = entities.exec(source))) {
      for (; offset < match.index; offset++) append(offset, source[offset])
      const point = Number(match[1])
      append(offset, point > 0 && point <= 0x10ffff ? String.fromCodePoint(point) : match[0])
      offset = entities.lastIndex
    }
    for (; offset < source.length; offset++) append(offset, source[offset])
    nodes.forEach((item, i) => { item.nodeValue = values[i] })
  }
  return new XMLSerializer().serializeToString(doc.documentElement)
}
