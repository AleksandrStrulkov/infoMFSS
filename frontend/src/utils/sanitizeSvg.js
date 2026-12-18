import DOMPurify from 'dompurify'

// Final parser-based boundary, applied AFTER our SVG geometry postprocessor.
// Only passive SVG geometry/text/styles are needed; no links, images or HTML.
export function sanitizeSvg(svg) {
  const clean = DOMPurify.sanitize(svg, {
    USE_PROFILES: { svg: true, svgFilters: false },
    FORBID_TAGS: ['foreignObject', 'script', 'a', 'image', 'use', 'animate', 'animateMotion', 'animateTransform', 'set'],
    FORBID_ATTR: ['href', 'xlink:href', 'src'],
    RETURN_DOM: true,
  })
  const unsafeCss = /url\s*\(|@|\\|expression\s*\(/i
  for (const element of clean.querySelectorAll('*')) {
    if (element.localName === 'style' && unsafeCss.test(element.textContent)) element.remove()
    if (unsafeCss.test(element.getAttribute('style') || '')) element.removeAttribute('style')
    for (const attribute of [...element.attributes]) {
      if (/url\s*\(/i.test(attribute.value) && !/^url\(\s*#[\w-]+\s*\)$/.test(attribute.value)) {
        element.removeAttribute(attribute.name)
      }
    }
  }
  const root = clean.querySelector('svg')
  if (!root) throw new Error('Не удалось подготовить безопасную SVG-схему.')
  return new XMLSerializer().serializeToString(root)
}
