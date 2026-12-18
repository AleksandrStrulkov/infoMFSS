import { renderDiagram } from './utils/renderDiagram.js'
import { useEffect, useRef, useState, Component } from 'react'
import { TransformWrapper, TransformComponent } from 'react-zoom-pan-pinch'
import {
  exportSvgFile,
  exportPngFile,
  exportPdfFile,
  downloadText,
} from './utils/exportDiagram.js'

import { fetchJson, groupMines, schemaUrl as buildSchemaUrl, validateUploadFile } from './utils/schemaApi.js'

const rootData = document.getElementById('root')?.dataset || {}
const schemasBase = rootData.schemasUrl || rootData.catalogUrl || '/power-circuit/schemas/'
const canUpload = rootData.canUpload === 'true'
const schemaUrl = (id) => buildSchemaUrl(schemasBase, id)

let renderCounter = 0

// цвет фона экспорта = фон канвы страницы в текущей теме
function themeBg() {
  const v = getComputedStyle(document.documentElement).getPropertyValue('--canvas-bg')
  return v ? String(v).trim() : document.documentElement.dataset.theme === 'light' ? '#f8fafc' : '#0b1220'
}

class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      return (
        <div className="error-panel">
          <h2>Непредвиденная ошибка приложения</h2>
          <pre>{String(this.state.error?.message || this.state.error)}</pre>
        </div>
      )
    }
    return this.props.children
  }
}

function SchemaViewer({ schemaFile, direction, lastSvgRef }) {
  const [renderError, setRenderError] = useState(null)
  const [rendered, setRendered] = useState(null)
  const schema = schemaFile?.data
  const schemaName = schemaFile?.name
  const renderKey = `${schemaFile?.id}:${direction}`

  useEffect(() => {
    let cancelled = false
    lastSvgRef.current = null

    const renderChart = async () => {
      if (!schema) return
      try {
        const normalized = await renderDiagram(schema, direction, `schema-render-${++renderCounter}`)
        if (!cancelled) {
          setRendered({ key: renderKey, svg: normalized })
          lastSvgRef.current = { key: renderKey, svg: normalized }
          setRenderError(null)
        }
      } catch (err) {
        if (!cancelled) {
          setRendered(null)
          lastSvgRef.current = null
          const detail = err?.message || String(err)
          setRenderError({ key: renderKey, message: `Ошибка в схеме "${schemaName}.json":\n${detail}` })
        }
      }
    }

    renderChart()
    return () => {
      cancelled = true
    }
  }, [schema, schemaName, direction, renderKey, lastSvgRef])

  if (renderError?.key === renderKey && schemaFile) {
    return (
      <div className="error-panel">
        <h2>Схема не построена</h2>
        <pre>{renderError.message}</pre>
      </div>
    )
  }

  if (!schemaFile) {
    return (
      <div className="error-panel">
        <h2>Схема не построена</h2>
        <p>Схема для этой шахты ещё не загружена.</p>
      </div>
    )
  }

  return (
    <div
      className="schema-svg"
      // SVG сгенерирован локальным mermaid из пользовательского JSON
      dangerouslySetInnerHTML={{ __html: rendered?.key === renderKey ? rendered.svg : '' }}
    />
  )
}

export default function App() {
  const [mineList, setMineList] = useState([])
  const [uploadBusy, setUploadBusy] = useState(false)
  const [uploadMessage, setUploadMessage] = useState('')
  const [savedSchema, setSavedSchema] = useState(null)
  const [retryRead, setRetryRead] = useState(0)
  const uploadLock = useRef(false)
  const fileInputRef = useRef(null)
  const catalogController = useRef(null)
  const uploadController = useRef(null)
  const [catalogLoading, setCatalogLoading] = useState(true)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [activeDir, setActiveDir] = useState('')
  const [activeFileId, setActiveFileId] = useState('')
  const [loadedSchema, setLoadedSchema] = useState(null)
  const transformRef = useRef(null)
  const lastSvgRef = useRef(null)
  const schemaData = loadedSchema?.id === activeFileId ? loadedSchema.data : null
  const schemaReady = Boolean(schemaData) && !loading && !catalogLoading && !loadError
  const requestIdRef = useRef(0)
  const mineFiles = mineList.find((m) => m.dir === activeDir)?.files ?? []
  const selected = mineFiles.find((file) => file.id === activeFileId) ?? null
  const mineTitle = mineList.find((m) => m.dir === activeDir)?.mine ?? activeDir

  useEffect(() => {
    const controller = new AbortController()
    catalogController.current = controller
    fetchJson(schemasBase, controller.signal)
      .then((catalog) => {
        const folders = groupMines(catalog.schemas)
        setMineList(folders)
        setActiveDir(folders[0]?.dir ?? '')
        setActiveFileId(folders[0]?.files[0]?.id ?? '')
      })
      .catch((error) => {
        if (error.name !== 'AbortError') setLoadError(error.message)
      })
      .finally(() => {
        if (!controller.signal.aborted) setCatalogLoading(false)
      })
    return () => {
      controller.abort()
      catalogController.current?.abort()
      uploadController.current?.abort()
    }
  }, [])

  useEffect(() => {
    requestIdRef.current += 1
    lastSvgRef.current = null
    setLoadedSchema(null)
    if (!activeFileId) {
      setLoading(false)
      return
    }
    setLoadError('')
    const controller = new AbortController()
    const requestId = requestIdRef.current
    setLoading(true)
    Promise.resolve()
      .then(() => {
        if (controller.signal.aborted || requestId !== requestIdRef.current) return null
        return fetchJson(schemaUrl(activeFileId), controller.signal)
      })
      .then((data) => {
        if (data && !controller.signal.aborted && requestId === requestIdRef.current) {
          setLoadedSchema({ id: activeFileId, data })
          setSavedSchema((saved) => saved?.id === activeFileId ? null : saved)
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted && requestId === requestIdRef.current && error.name !== 'AbortError') {
          setLoadError(error.message)
        }
      })
      .finally(() => {
        if (!controller.signal.aborted && requestId === requestIdRef.current) setLoading(false)
      })
    return () => controller.abort()
  }, [activeFileId, retryRead])
  const [direction, setDirection] = useState('TD')
  const renderKey = `${activeFileId}:${direction}`
  const [theme, setTheme] = useState(() =>
    document.documentElement.dataset.theme === 'light' ? 'light' : 'dark',
  )
  const [exportMenuOpen, setExportMenuOpen] = useState(false)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  const openSavedSchema = async (saved) => {
    catalogController.current?.abort()
    const controller = new AbortController()
    catalogController.current = controller
    setCatalogLoading(true)
    // Immediately invalidate old fetch/render/export before updating the catalog.
    requestIdRef.current += 1
    lastSvgRef.current = null
    setLoadedSchema(null)
    setActiveDir(saved.mine)
    setActiveFileId('')
    setLoadError('')
    try {
      const catalog = await fetchJson(schemasBase, controller.signal)
      if (controller.signal.aborted) return
      const groups = groupMines(catalog.schemas)
      if (!groups.some((group) => group.files.some((file) => file.id === saved.id))) {
        throw new Error('Сохранённая схема отсутствует в каталоге.')
      }
      setMineList(groups)
      setActiveFileId(saved.id)
      setRetryRead((value) => value + 1)
      transformRef.current?.resetTransform()
    } catch (error) {
      if (!controller.signal.aborted) setLoadError(error.message)
    } finally {
      if (!controller.signal.aborted) setCatalogLoading(false)
    }
  }

  const handleUpload = async (event) => {
    const file = event.target.files?.[0]
    if (!file || uploadLock.current) return
    uploadLock.current = true
    setUploadBusy(true)
    setUploadMessage('')
    try {
      validateUploadFile(file)
      if (!rootData.uploadUrl || !rootData.csrfToken) throw new Error('Обновите страницу для получения CSRF-токена.')
      const form = new FormData()
      form.append('file', file)
      const controller = new AbortController()
      uploadController.current = controller
      const result = await fetchJson(rootData.uploadUrl, controller.signal, {
        method: 'POST', body: form, expectedStatus: 201, headers: { 'X-CSRFToken': rootData.csrfToken },
      })
      const saved = result.schema
      if (!saved || !/^db\/[1-9][0-9]*$/.test(saved.id) ||
          typeof saved.mine !== 'string' || typeof saved.name !== 'string') {
        throw new Error('Сервер вернул некорректное подтверждение сохранения. Обновите каталог перед повторной загрузкой.')
      }
      setSavedSchema(saved)
      setUploadMessage('Схема сохранена в БД.')
      await openSavedSchema(saved)
    } catch (error) {
      if (error.name !== 'AbortError') setUploadMessage(error.message)
    } finally {
      uploadLock.current = false
      setUploadBusy(false)
      event.target.value = ''
    }
  }

  const handleExport = async (kind) => {
    setExportMenuOpen(false)
    if (!selected || !schemaReady) return
    try {
      if (kind === 'json') {
        const pretty = JSON.stringify(schemaData, null, 2)
        downloadText(pretty, `${mineTitle}-${selected.name}.json`, 'application/json')
        return
      }
      const rendered = lastSvgRef.current
      if (!rendered || rendered.key !== renderKey) {
        window.alert('Схема ещё не отрисована — подождите, пока она построится.')
        return
      }
      const svgText = rendered.svg
      if (kind === 'svg') exportSvgFile(svgText, `${mineTitle}-${selected.name}`)
      else if (kind === 'png') await exportPngFile(svgText, `${mineTitle}-${selected.name}`, 2, themeBg())
      else if (kind === 'pdf') await exportPdfFile(svgText, `${mineTitle}-${selected.name}`, 2, themeBg())
    } catch (err) {
      window.alert(`Ошибка экспорта: ${err.message || err}`)
    }
  }

  return (
    <div className="app">
      <header className="toolbar">
        <div className="toolbar-title">
          <a className="toolbar-home" href="/">InfoMFSS</a> · Схемы электроснабжения
        </div>

        <label className="toolbar-field">
          Шахта:
          <select
            disabled={uploadBusy || catalogLoading}
            value={activeDir}
            onChange={(e) => {
              const dir = e.target.value
              const folder = mineList.find((m) => m.dir === dir) ?? null
              requestIdRef.current += 1
              lastSvgRef.current = null
              setLoadedSchema(null)
              setLoading(true)
              setActiveDir(dir)
              setActiveFileId(folder?.files[0]?.id ?? '')
              transformRef.current?.resetTransform()
            }}
          >
            {mineList.map((m) => (
              <option key={m.dir} value={m.dir}>
                {m.mine}
              </option>
            ))}
          </select>
        </label>

        <label className="toolbar-field">
          Схема:
          <select
            disabled={uploadBusy || catalogLoading}
            value={activeFileId}
            onChange={(e) => {
              requestIdRef.current += 1
              lastSvgRef.current = null
              setLoadedSchema(null)
              setLoading(true)
              setActiveFileId(e.target.value)
              transformRef.current?.resetTransform()
            }}
          >
            {mineFiles.map((file) => (
              <option key={file.id} value={file.id}>
                {file.label}
              </option>
            ))}
          </select>
        </label>

        <button
          type="button"
          className="toolbar-btn"
          onClick={() => {
            lastSvgRef.current = null
            setDirection((d) => (d === 'TD' ? 'LR' : 'TD'))
          }}
          title="Ориентация схемы"
        >
          Ориентация: {direction === 'TD' ? 'сверху вниз' : 'слева направо'}
        </button>

        <button
          type="button"
          className="toolbar-btn"
          onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
          title="Переключить фон"
        >
          Тема: {theme === 'dark' ? 'тёмная' : 'светлая'}
        </button>

        <div className="dropdown">
          <button
            type="button"
            className="toolbar-btn"
            onClick={() => setExportMenuOpen((open) => !open)}
          >
            Экспорт ▾
          </button>
          {exportMenuOpen && (
            <div className="dropdown-menu">
              <button type="button" onClick={() => handleExport('svg')}>
                SVG (вектор)
              </button>
              <button type="button" onClick={() => handleExport('png')}>
                PNG (2×)
              </button>
              <button type="button" onClick={() => handleExport('pdf')}>
                PDF (альбом/книжный по размеру)
              </button>
              <button type="button" onClick={() => handleExport('json')}>
                JSON (исходник)
              </button>
            </div>
          )}
        </div>

        {canUpload && (
          <div className="toolbar-field">
            <input ref={fileInputRef} type="file" accept=".json,application/json" hidden
              disabled={uploadBusy} onChange={handleUpload} aria-label="JSON-схема" />
            <button type="button" className="toolbar-btn" disabled={uploadBusy}
              onClick={() => fileInputRef.current?.click()}>
              {uploadBusy ? 'Сохранение…' : 'Загрузить JSON'}
            </button>
            <small>До 2 MiB · сохранение в БД</small>
          </div>
        )}
        <div className="toolbar-spacer" />

        <button type="button" className="toolbar-btn" onClick={() => transformRef.current?.zoomIn()}>
          Zoom +
        </button>
        <button type="button" className="toolbar-btn" onClick={() => transformRef.current?.zoomOut()}>
          Zoom −
        </button>
        <button
          type="button"
          className="toolbar-btn"
          onClick={() => transformRef.current?.resetTransform()}
        >
          Reset
        </button>
      </header>

      <div role="status" aria-live="polite">
        {uploadMessage && <p>{uploadMessage}</p>}
        {savedSchema && !catalogLoading && !loading && (
          <p>Схема сохранена, не удалось загрузить для просмотра.
            <button type="button" onClick={() => openSavedSchema(savedSchema)}>Повторить чтение</button>
          </p>
        )}
      </div>
      <main className="workspace">
        <ErrorBoundary>
          <TransformWrapper
            ref={transformRef}
            minScale={0.1}
            maxScale={6}
            centerOnInit={false}
            centerZoomedOut={false}
            limitToBounds={false}
            panning={{ velocityDisabled: true }}
            wheel={{ step: 0.15 }}
            doubleClick={{ disabled: false, step: 1.3 }}
          >
            <TransformComponent wrapperClass="workspace-canvas" contentClass="workspace-content">
              {catalogLoading || loading || (activeFileId && !schemaData && !loadError) ? (
                <p>Загрузка схемы…</p>
              ) : loadError ? (
                <div className="error-panel">
                  <h2>Не удалось загрузить схему</h2>
                  <p>{loadError}</p>
                </div>
              ) : mineList.length === 0 ? (
                <div className="error-panel"><p>Пока нет доступных схем.</p></div>
              ) : (
                <SchemaViewer
                  key={activeFileId}
                  schemaFile={schemaData ? { ...selected, data: schemaData } : null}
                  direction={direction}
                  lastSvgRef={lastSvgRef}
                />
              )}
            </TransformComponent>
          </TransformWrapper>
        </ErrorBoundary>
      </main>
    </div>
  )
}
