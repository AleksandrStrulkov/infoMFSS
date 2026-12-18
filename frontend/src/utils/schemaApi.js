export const MAX_UPLOAD_BYTES = 2 * 1024 * 1024

export function schemaUrl(base, id) {
  const parts = String(id).split('/')
  if (parts.length !== 2 || !(
    (parts[0] === 'db' && /^[1-9][0-9]*$/.test(parts[1])) ||
    (/^mine_[1-9][0-9]*$/.test(parts[0]) && parts[1].endsWith('.json') && !/[\\\x00-\x1f]/.test(parts[1]))
  )) throw new Error('Некорректный идентификатор схемы.')
  return `${base}${parts.map(encodeURIComponent).join('/')}/`
}

export function groupMines(schemas) {
  if (!Array.isArray(schemas)) throw new Error('Некорректный каталог схем.')
  const groups = new Map()
  for (const schema of schemas) {
    if (!schema || !['id', 'mine', 'name'].every((key) => typeof schema[key] === 'string')) {
      throw new Error('Некорректный каталог схем.')
    }
    if (!groups.has(schema.mine)) groups.set(schema.mine, { dir: schema.mine, mine: schema.mine, files: [] })
    groups.get(schema.mine).files.push(schema)
  }
  return [...groups.values()].map((group) => ({
    ...group,
    files: group.files.map((file) => ({
      ...file,
      label: `${file.name}.json${group.files.some((other) => other.id !== file.id && other.name === file.name)
        ? file.id.startsWith('db/') ? ' (БД)' : ' (файл)' : ''}`,
    })),
  }))
}

export async function fetchJson(url, signal, options = {}) {
  const { expectedStatus, ...requestOptions } = options
  const response = await fetch(url, { ...requestOptions, credentials: 'same-origin', signal, redirect: 'manual' })
  if (response.type === 'opaqueredirect' || response.redirected || [0, 401, 302].includes(response.status)) {
    throw new Error('Сессия истекла. Войдите снова и обновите страницу.')
  }
  const isJson = response.headers.get('content-type')?.toLowerCase().includes('application/json')
  // Never display server HTML or arbitrary server messages in the UI.
  if (!response.ok) {
    const messages = {
      400: 'Некорректная JSON-схема. Проверьте структуру и ограничения файла.',
      403: 'Доступ запрещён. Обновите страницу и проверьте права доступа.',
      409: 'Схема с таким названием уже существует. Переименуйте файл.',
      413: 'Файл слишком большой. Уменьшите его до 2 MiB.',
    }
    throw new Error(messages[response.status] || `Ошибка сервера (HTTP ${response.status}). Повторите попытку позже.`)
  }
  if (!isJson) throw new Error('Сервер вернул не JSON. Возможно, требуется повторный вход.')
  if (expectedStatus && response.status !== expectedStatus) {
    throw new Error(`Сервер вернул неожиданный статус (HTTP ${response.status}). Обновите каталог перед повторной загрузкой.`)
  }
  return response.json()
}

export function validateUploadFile(file) {
  if (!/\.json$/i.test(file.name)) throw new Error('Выберите файл с расширением .json.')
  if (file.size > MAX_UPLOAD_BYTES) throw new Error('Файл слишком большой. Уменьшите его до 2 MiB.')
}
