import { useEffect, useRef, useState } from 'react'
import mermaidUrl from 'mermaid/dist/mermaid.min.js?url'
import frameUrl from './mermaidFrame.js?url&no-inline'
import { api, errorMessage, type MermaidDiagram } from './api'

type Images = Record<string, string>

export function hasMermaid(markdown: string) {
  return /^[ \t]*(?:`{3,}|~{3,})[ \t]*mermaid[ \t]*\r?$/im.test(markdown)
}

// Send only diagram source to the frame. Never insert Mermaid's SVG into the workbench DOM.
function renderPngs(diagrams: MermaidDiagram[], signal: AbortSignal): Promise<Images> {
  const frame = document.createElement('iframe')
  frame.setAttribute('sandbox', 'allow-scripts')
  frame.setAttribute('aria-hidden', 'true')
  frame.style.cssText = 'position:fixed;left:-10000px;top:0;width:1200px;height:900px;visibility:hidden'
  const nonce = crypto.getRandomValues(new Uint32Array(4)).join('')
  frame.srcdoc = `<!doctype html><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'nonce-${nonce}'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'">
    <script nonce="${nonce}" src="${mermaidUrl}"></script>
    <script nonce="${nonce}" src="${frameUrl}"></script><body></body>`
  const channel = new MessageChannel()
  let timer: number
  return new Promise<Images>((resolve, reject) => {
    timer = window.setTimeout(() => reject(new Error('图表渲染超时，请刷新页面或拆分图表')), 30000)
    signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    channel.port1.onmessage = ({ data }) => {
      if (data.error) reject(new Error(data.error))
      else resolve(data.images)
    }
    frame.onload = () => frame.contentWindow?.postMessage(diagrams, '*', [channel.port2])
    document.body.appendChild(frame)
  }).finally(() => {
    window.clearTimeout(timer)
    channel.port1.close()
    frame.remove()
  })
}

interface Source {
  content_markdown: string
  content_html: string
  theme: string
  subtitle: string
  autoLayout?: boolean
}

interface Layout {
  template: string
  preview: string
  images: Images
  pending: boolean
  error: string
}

export function useMermaid(source: Source | null): Layout {
  const markdown = source?.content_markdown || ''
  const html = source?.autoLayout ? '' : source?.content_html || ''
  const theme = source?.theme || ''
  const subtitle = source?.subtitle || ''
  const enabled = (source?.autoLayout && !!markdown.trim()) || hasMermaid(markdown) || html.includes('data-mermaid=')
  const key = enabled ? JSON.stringify([markdown, html, theme, subtitle]) : ''
  const [result, setResult] = useState<(Layout & { key: string }) | null>(null)
  const cache = useRef<Images>({})

  useEffect(() => {
    if (!key) {
      setResult(null)
      cache.current = {}
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    const timer = window.setTimeout(async () => {
      let template = html
      try {
        const layout = await api.renderWritingHtml({
          content_markdown: markdown, content_html: html, theme, subtitle,
        })
        if (signal.aborted) return
        template = layout.content_html
        const diagrams = layout.mermaid_diagrams
        const missing = diagrams.filter(d => d.error || !cache.current[d.id])
        const generated = missing.length ? await renderPngs(missing, signal) : {}
        if (signal.aborted) return
        const images: Images = {}
        let total = 0
        for (const { id } of diagrams) {
          if (images[id]) continue
          images[id] = generated[id] || cache.current[id]
          total += images[id].length
        }
        if (total > 8 * 1024 * 1024) throw new Error('图表总大小超出提交限制，请减少图表数量')
        cache.current = images
        const preview = template.replace(/<img data-mermaid="([a-f0-9]{64})"/g,
          (_, id) => `<img src="data:image/png;base64,${images[id]}"`)
        setResult({ key, template, preview, images, pending: false, error: '' })
      } catch (err) {
        if (!signal.aborted) {
          setResult({ key, template, preview: template, images: {}, pending: false, error: errorMessage(err) })
        }
      }
    }, 350)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [key, markdown, html, theme, subtitle])

  if (key && result?.key === key) return result
  return { template: html, preview: html, images: {}, pending: Boolean(key), error: '' }
}
