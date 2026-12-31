// Classic script loaded only in an opaque-origin, network-restricted sandbox.
async function pngFromSvg(svg) {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
  const root = doc.documentElement
  const box = root.viewBox?.baseVal
  if (!box || !(box.width > 0 && box.height > 0)) throw new Error('无法获取图表尺寸')
  root.removeAttribute('style')
  root.setAttribute('width', String(box.width))
  root.setAttribute('height', String(box.height))
  const image = new Image()
  image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(root))
  await image.decode()

  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('浏览器未启用 Canvas')
  const scale = Math.min(3, 2400 / box.width, 4800 / box.height)
  for (let factor = scale; factor >= scale * 0.3; factor *= 0.8) {
    canvas.width = Math.ceil(box.width * factor)
    canvas.height = Math.ceil(box.height * factor)
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height)
    const png = canvas.toDataURL('image/png').split(',')[1]
    if (png && png.length * 0.75 < 1024 * 1024) return png
  }
  throw new Error('PNG 无法压缩到 1 MB 以下，请拆分图表')
}

window.addEventListener('message', async event => {
  if (event.source !== parent || !event.ports[0]) return
  const port = event.ports[0]
  let line = 0
  try {
    if (!window.mermaid) throw new Error('无法加载本地 Mermaid 组件，请刷新页面')
    mermaid.initialize({
      startOnLoad: false, securityLevel: 'strict', htmlLabels: false,
      suppressErrorRendering: true, maxTextSize: 50000, maxEdges: 500,
      fontFamily: 'Arial, "PingFang SC", "Microsoft YaHei", sans-serif',
      secure: ['secure', 'securityLevel', 'startOnLoad', 'maxTextSize', 'maxEdges',
        'htmlLabels', 'themeCSS', 'dompurifyConfig', 'suppressErrorRendering'],
    })
    const images = {}
    let size = 0
    for (const diagram of event.data) {
      line = diagram.line
      if (diagram.error) throw new Error(diagram.error)
      if (images[diagram.id]) continue
      const { svg } = await mermaid.render('diagram-' + line, diagram.source)
      const png = await pngFromSvg(svg)
      size += png.length
      if (size > 8 * 1024 * 1024) throw new Error('图表总大小超出提交限制，请减少图表数量')
      images[diagram.id] = png
    }
    port.postMessage({ images })
  } catch (err) {
    const detail = String(err?.message || err).slice(0, 180)
    port.postMessage({ error: line ? '第 ' + line + ' 行的 Mermaid 图表生成失败，' + detail : detail })
  }
}, { once: true })
