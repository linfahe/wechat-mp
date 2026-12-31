import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Card, Checkbox, Collapse, Descriptions, Drawer, Empty, Input,
  Modal, Popconfirm, Segmented, Space, Spin, Switch, Table, Tabs, Tag, Tooltip,
  message, type TableColumnsType,
} from 'antd'
import {
  CloudDownloadOutlined, CloudSyncOutlined, CopyOutlined, DeleteOutlined,
  EditOutlined, EyeOutlined, FileTextOutlined, PlusOutlined, ReloadOutlined,
  SearchOutlined, SettingOutlined,
} from '@ant-design/icons'
import {
  api, errorMessage,
  type Draft, type DraftArticle, type DraftDetail,
} from './api'

interface EditorArticleState {
  article_type: 'news' | 'newspic'
  title: string
  author: string
  digest: string
  content: string
  content_source_url: string
  thumb_media_id: string
  need_open_comment: boolean
  only_fans_can_comment: boolean
  image_media_ids: string[]
  pic_crop_235_1: string
  pic_crop_1_1: string
  cover_info_json: string
  product_info_json: string
}

function emptyArticle(): EditorArticleState {
  return {
    article_type: 'news',
    title: '',
    author: '',
    digest: '',
    content: '',
    content_source_url: '',
    thumb_media_id: '',
    need_open_comment: false,
    only_fans_can_comment: false,
    image_media_ids: [''],
    pic_crop_235_1: '',
    pic_crop_1_1: '',
    cover_info_json: '',
    product_info_json: '',
  }
}

function articleToEditorState(article?: DraftArticle): EditorArticleState {
  if (!article) return emptyArticle()
  const imageIds = article.image_info?.image_list?.map(item => item.image_media_id || '') ?? []
  return {
    article_type: article.article_type === 'newspic' ? 'newspic' : 'news',
    title: article.title || '',
    author: article.author || '',
    digest: article.digest || '',
    content: article.content || '',
    content_source_url: article.content_source_url || '',
    thumb_media_id: article.thumb_media_id || '',
    need_open_comment: Boolean(article.need_open_comment),
    only_fans_can_comment: Boolean(article.only_fans_can_comment),
    image_media_ids: imageIds.length ? imageIds : [''],
    pic_crop_235_1: article.pic_crop_235_1 || '',
    pic_crop_1_1: article.pic_crop_1_1 || '',
    cover_info_json: article.cover_info ? JSON.stringify(article.cover_info, null, 2) : '',
    product_info_json: article.product_info ? JSON.stringify(article.product_info, null, 2) : '',
  }
}

function editorStateToPayload(state: EditorArticleState, label: string): DraftArticle {
  const title = state.title.trim()
  if (!title) throw new Error(`${label}：标题不能为空`)
  if (state.article_type === 'news') {
    if (!state.thumb_media_id.trim()) throw new Error(`${label}：图文消息必须填写封面永久素材 ID（thumb_media_id）`)
    if (!state.content.trim()) throw new Error(`${label}：图文消息正文不能为空`)
  }
  const payload: DraftArticle = {
    article_type: state.article_type,
    title,
    content: state.content,
    need_open_comment: state.need_open_comment ? 1 : 0,
    only_fans_can_comment: state.only_fans_can_comment ? 1 : 0,
  }
  if (state.author.trim()) payload.author = state.author.trim()
  if (state.digest.trim()) payload.digest = state.digest.trim()
  if (state.content_source_url.trim()) payload.content_source_url = state.content_source_url.trim()
  if (state.thumb_media_id.trim()) payload.thumb_media_id = state.thumb_media_id.trim()
  if (state.pic_crop_235_1.trim()) payload.pic_crop_235_1 = state.pic_crop_235_1.trim()
  if (state.pic_crop_1_1.trim()) payload.pic_crop_1_1 = state.pic_crop_1_1.trim()

  if (state.article_type === 'newspic') {
    const cleanedImages = state.image_media_ids.map(item => item.trim()).filter(Boolean)
    if (!cleanedImages.length) {
      throw new Error(`${label}：图片消息至少需要填写 1 个图片永久素材 ID`)
    }
    if (cleanedImages.length > 20) {
      throw new Error(`${label}：图片消息最多支持 20 张图片`)
    }
    payload.image_info = {
      image_list: cleanedImages.map(id => ({ image_media_id: id })),
    }
  }

  if (state.cover_info_json.trim()) {
    try {
      const parsed = JSON.parse(state.cover_info_json)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('cover_info 必须是 JSON 对象')
      }
      payload.cover_info = parsed
    } catch (err) {
      throw new Error(`${label}：cover_info JSON 格式错误（${errorMessage(err)}）`)
    }
  }

  if (state.product_info_json.trim()) {
    try {
      const parsed = JSON.parse(state.product_info_json)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('product_info 必须是 JSON 对象')
      }
      payload.product_info = parsed
    } catch (err) {
      throw new Error(`${label}：product_info JSON 格式错误（${errorMessage(err)}）`)
    }
  }

  return payload
}

function formatTime(value: number | string | null | undefined) {
  if (!value) return '—'
  return new Date(typeof value === 'number' ? value * 1000 : value)
    .toLocaleString('zh-CN', { hour12: false })
}

function buildPreviewDoc(article: { title?: string; author?: string; content?: string; article_type?: string }) {
  const safeTitle = (article.title || '无标题').replace(/[<>&"]/g, ch => (
    { '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' }[ch] || ch
  ))
  const safeAuthor = (article.author || '').replace(/[<>&"]/g, ch => (
    { '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' }[ch] || ch
  ))
  const body = article.article_type === 'newspic'
    ? `<pre style="white-space:pre-wrap;font-family:inherit;margin:0">${(article.content || '').replace(/[<>&]/g, ch => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[ch] || ch))}</pre>`
    : (article.content || '<p style="color:#88999a">暂无正文内容</p>')
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  body { margin: 0; padding: 20px; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; color: #1f2d30; line-height: 1.75; word-break: break-word; }
  h1.mp-title { font-size: 21px; line-height: 1.4; margin: 0 0 8px; }
  .mp-meta { font-size: 13px; color: #758688; margin-bottom: 18px; padding-bottom: 12px; border-bottom: 1px solid #edf2f0; }
  img { max-width: 100%; height: auto; border-radius: 6px; }
  p { margin: 0 0 12px; }
</style>
</head>
<body>
  <h1 class="mp-title">${safeTitle}</h1>
  ${safeAuthor ? `<div class="mp-meta">作者：${safeAuthor}</div>` : ''}
  <article>${body}</article>
</body>
</html>`
}

function ArticleFormFields({
  value,
  onChange,
}: {
  value: EditorArticleState
  onChange: (next: EditorArticleState) => void
}) {
  const [contentTab, setContentTab] = useState<'edit' | 'preview'>('edit')
  const contentBytes = useMemo(() => new TextEncoder().encode(value.content).length, [value.content])

  const update = <K extends keyof EditorArticleState>(key: K, fieldValue: EditorArticleState[K]) => {
    onChange({ ...value, [key]: fieldValue })
  }

  return (
    <div className="editor-fields">
      <div className="editor-field">
        <label>文章类型（article_type）</label>
        <Segmented
          value={value.article_type}
          onChange={v => update('article_type', v as 'news' | 'newspic')}
          options={[
            { label: '图文消息 (news)', value: 'news' },
            { label: '图片消息 (newspic)', value: 'newspic' },
          ]}
        />
      </div>

      <div className="editor-field">
        <label>标题（title）<span className="required-star">*</span></label>
        <Input
          value={value.title}
          onChange={e => update('title', e.target.value)}
          placeholder="请输入草稿标题（微信官方建议不超过 32 个字）"
          showCount
          maxLength={64}
          status={value.title.length > 32 ? 'warning' : undefined}
        />
        {value.title.length > 32 && (
          <div className="field-hint field-hint-warn">当前 {value.title.length} 字，超过 32 字可能触发微信 45003 错误</div>
        )}
      </div>

      <div className="two-columns">
        <div className="editor-field">
          <label>作者（author）</label>
          <Input
            value={value.author}
            onChange={e => update('author', e.target.value)}
            placeholder="选填，建议不超过 16 字"
            maxLength={32}
          />
        </div>
        <div className="editor-field">
          <label>
            封面永久素材 ID（thumb_media_id）
            {value.article_type === 'news' && <span className="required-star">*</span>}
          </label>
          <Input
            value={value.thumb_media_id}
            onChange={e => update('thumb_media_id', e.target.value)}
            placeholder={value.article_type === 'news' ? '必填，永久素材 MediaID' : '图片消息选填（默认取首张图片）'}
          />
        </div>
      </div>

      <div className="editor-field">
        <label>摘要（digest）</label>
        <Input.TextArea
          rows={2}
          value={value.digest}
          onChange={e => update('digest', e.target.value)}
          placeholder="仅单图文生效，不填则微信自动抓取正文前 54 个字"
          showCount
          maxLength={120}
        />
      </div>

      {value.article_type === 'newspic' && (
        <div className="editor-field">
          <label>图片列表（image_info.image_list，最多 20 张，首张为封面）<span className="required-star">*</span></label>
          <div className="image-id-list">
            {value.image_media_ids.map((id, idx) => (
              <div className="image-id-row" key={idx}>
                <Input
                  value={id}
                  onChange={e => {
                    const next = [...value.image_media_ids]
                    next[idx] = e.target.value
                    update('image_media_ids', next)
                  }}
                  placeholder={`第 ${idx + 1} 张图片永久素材 image_media_id`}
                />
                {value.image_media_ids.length > 1 && (
                  <Button
                    danger
                    type="text"
                    icon={<DeleteOutlined />}
                    onClick={() => update('image_media_ids', value.image_media_ids.filter((_, i) => i !== idx))}
                  />
                )}
              </div>
            ))}
            {value.image_media_ids.length < 20 && (
              <Button
                size="small"
                icon={<PlusOutlined />}
                onClick={() => update('image_media_ids', [...value.image_media_ids, ''])}
              >
                添加图片素材 ID
              </Button>
            )}
          </div>
        </div>
      )}

      <div className="editor-field">
        <div className="field-label-row">
          <label>正文内容（content）{value.article_type === 'news' && <span className="required-star">*</span>}</label>
          <span className="field-hint">
            {value.content.length} 字符 · {(contentBytes / 1024).toFixed(1)} KB（限 2 万字符 / 1MB）
          </span>
        </div>
        <Tabs
          size="small"
          activeKey={contentTab}
          onChange={key => setContentTab(key as 'edit' | 'preview')}
          items={[
            {
              key: 'edit',
              label: value.article_type === 'news' ? 'HTML 正文' : '文本正文',
              children: (
                <Input.TextArea
                  rows={10}
                  className="code-textarea"
                  value={value.content}
                  onChange={e => update('content', e.target.value)}
                  placeholder={value.article_type === 'news'
                    ? '<p>请输入公众号 HTML 正文，图片 URL 需来源于微信上传图文图片接口</p>'
                    : '请输入图片消息文本内容'}
                />
              ),
            },
            {
              key: 'preview',
              label: '安全预览',
              children: (
                <iframe
                  title="草稿正文预览"
                  className="preview-frame"
                  sandbox=""
                  srcDoc={buildPreviewDoc(value)}
                />
              ),
            },
          ]}
        />
      </div>

      <div className="editor-field">
        <label>原文链接（content_source_url）</label>
        <Input
          value={value.content_source_url}
          onChange={e => update('content_source_url', e.target.value)}
          placeholder="选填，点击「阅读原文」后跳转的 URL"
        />
      </div>

      <div className="switch-row">
        <Space>
          <Switch checked={value.need_open_comment} onChange={v => update('need_open_comment', v)} />
          <span>打开评论（need_open_comment）</span>
        </Space>
        <Space>
          <Switch
            checked={value.only_fans_can_comment}
            disabled={!value.need_open_comment}
            onChange={v => update('only_fans_can_comment', v)}
          />
          <span>仅粉丝可评论（only_fans_can_comment）</span>
        </Space>
      </div>

      <Collapse
        size="small"
        items={[
          {
            key: 'advanced',
            label: '高级选项（封面裁剪 cover_info / 商品信息 product_info）',
            children: (
              <div className="editor-fields">
                <div className="two-columns">
                  <div className="editor-field">
                    <label>封面裁剪 2.35:1（pic_crop_235_1）</label>
                    <Input
                      value={value.pic_crop_235_1}
                      onChange={e => update('pic_crop_235_1', e.target.value)}
                      placeholder="例如 0_0_1_0.5"
                    />
                  </div>
                  <div className="editor-field">
                    <label>封面裁剪 1:1（pic_crop_1_1）</label>
                    <Input
                      value={value.pic_crop_1_1}
                      onChange={e => update('pic_crop_1_1', e.target.value)}
                      placeholder="例如 0.2_0_0.8_1"
                    />
                  </div>
                </div>
                <div className="editor-field">
                  <label>cover_info（JSON 对象，选填）</label>
                  <Input.TextArea
                    rows={3}
                    className="code-textarea"
                    value={value.cover_info_json}
                    onChange={e => update('cover_info_json', e.target.value)}
                    placeholder='{"crop_percent_list":[{"ratio":"1_1","x1":"0","y1":"0","x2":"1","y2":"1"}]}'
                  />
                </div>
                <div className="editor-field">
                  <label>product_info（JSON 对象，选填）</label>
                  <Input.TextArea
                    rows={2}
                    className="code-textarea"
                    value={value.product_info_json}
                    onChange={e => update('product_info_json', e.target.value)}
                    placeholder='{"footer_product_info":{"product_key":""}}'
                  />
                </div>
              </div>
            ),
          },
        ]}
      />
    </div>
  )
}

export function Drafts() {
  const [messageApi, contextHolder] = message.useMessage()

  // Local drafts list
  const [items, setItems] = useState<Draft[]>([])
  const [localTotal, setLocalTotal] = useState(0)
  const [loadingList, setLoadingList] = useState(true)
  const [listError, setListError] = useState('')
  const [keyword, setKeyword] = useState('')

  // WeChat count & switch status
  const [remoteCount, setRemoteCount] = useState<number | null>(null)
  const [loadingCount, setLoadingCount] = useState(false)
  const [switchInfo, setSwitchInfo] = useState<{ is_open: boolean | null; message: string } | null>(null)
  const [loadingSwitch, setLoadingSwitch] = useState(false)
  const [switchModalOpen, setSwitchModalOpen] = useState(false)
  const [enablingSwitch, setEnablingSwitch] = useState(false)

  // Sync modal
  const [syncModalOpen, setSyncModalOpen] = useState(false)
  const [syncIncludeContent, setSyncIncludeContent] = useState(true)
  const [syncPruneMissing, setSyncPruneMissing] = useState(false)
  const [syncing, setSyncing] = useState(false)

  // Fetch by media_id modal (draft/get)
  const [fetchModalOpen, setFetchModalOpen] = useState(false)
  const [fetchMediaId, setFetchMediaId] = useState('')
  const [fetchingById, setFetchingById] = useState(false)

  // Detail drawer
  const [detailOpen, setDetailOpen] = useState(false)
  const [detailDraft, setDetailDraft] = useState<DraftDetail | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [detailArticleIndex, setDetailArticleIndex] = useState(0)

  // Editor drawer (create & update)
  const [editorOpen, setEditorOpen] = useState(false)
  const [editorMode, setEditorMode] = useState<'create' | 'edit'>('create')
  const [editorMediaId, setEditorMediaId] = useState('')
  const [editorArticles, setEditorArticles] = useState<EditorArticleState[]>([emptyArticle()])
  const [editorActiveIndex, setEditorActiveIndex] = useState(0)
  const [savingEditor, setSavingEditor] = useState(false)
  const [loadingEditorSource, setLoadingEditorSource] = useState(false)

  const [deletingId, setDeletingId] = useState<string | null>(null)

  const loadLocalDrafts = useCallback(async (searchText = keyword) => {
    setLoadingList(true)
    setListError('')
    try {
      const result = await api.drafts({ limit: 100, q: searchText.trim() || undefined })
      setItems(result.items)
      setLocalTotal(result.total ?? result.items.length)
    } catch (err) {
      setListError(errorMessage(err))
    } finally {
      setLoadingList(false)
    }
  }, [keyword])

  useEffect(() => {
    loadLocalDrafts('')
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  async function refreshWechatCount() {
    setLoadingCount(true)
    try {
      const res = await api.draftCount()
      setRemoteCount(res.total_count ?? 0)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setLoadingCount(false)
    }
  }

  async function checkSwitchStatus() {
    setLoadingSwitch(true)
    try {
      const res = await api.switchDraft(true)
      setSwitchInfo({ is_open: res.is_open ?? null, message: res.message })
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setLoadingSwitch(false)
    }
  }

  async function confirmEnableSwitch() {
    setEnablingSwitch(true)
    try {
      const res = await api.switchDraft(false, true)
      setSwitchInfo({ is_open: res.is_open ?? true, message: res.message })
      setSwitchModalOpen(false)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setEnablingSwitch(false)
    }
  }

  async function runSync() {
    setSyncing(true)
    try {
      const res = await api.syncDrafts({
        no_content: syncIncludeContent ? 0 : 1,
        prune_missing: syncPruneMissing,
      })
      if (typeof res.total_count === 'number') setRemoteCount(res.total_count)
      setSyncModalOpen(false)
      messageApi.success(res.message)
      await loadLocalDrafts()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setSyncing(false)
    }
  }

  async function openDetail(mediaId: string, forceRemote = false) {
    setDetailOpen(true)
    setDetailArticleIndex(0)
    setLoadingDetail(true)
    try {
      if (forceRemote) {
        const remote = await api.getWechatDraft(mediaId)
        if (remote.draft) setDetailDraft(remote.draft)
        messageApi.success(remote.message)
        await loadLocalDrafts()
      } else {
        const local = await api.localDraftDetail(mediaId)
        setDetailDraft(local.draft)
      }
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setLoadingDetail(false)
    }
  }

  async function fetchSingleDraftById() {
    const cleaned = fetchMediaId.trim()
    if (!cleaned) {
      messageApi.warning('请输入要获取的草稿 media_id')
      return
    }
    setFetchingById(true)
    try {
      const res = await api.getWechatDraft(cleaned)
      setFetchModalOpen(false)
      setFetchMediaId('')
      messageApi.success(res.message)
      await loadLocalDrafts()
      if (res.draft) {
        setDetailDraft(res.draft)
        setDetailArticleIndex(0)
        setDetailOpen(true)
      }
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setFetchingById(false)
    }
  }

  function openCreateEditor() {
    setEditorMode('create')
    setEditorMediaId('')
    setEditorArticles([emptyArticle()])
    setEditorActiveIndex(0)
    setEditorOpen(true)
  }

  async function openEditEditor(draft: Draft) {
    setEditorMode('edit')
    setEditorMediaId(draft.media_id)
    setEditorActiveIndex(0)
    setEditorOpen(true)
    setLoadingEditorSource(true)
    try {
      let detail: DraftDetail | undefined
      if (draft.has_content) {
        const local = await api.localDraftDetail(draft.media_id)
        detail = local.draft
      } else {
        const remote = await api.getWechatDraft(draft.media_id)
        detail = remote.draft
        await loadLocalDrafts()
      }
      const list = detail?.news_item?.length
        ? detail.news_item.map(articleToEditorState)
        : [emptyArticle()]
      setEditorArticles(list)
    } catch (err) {
      messageApi.error(`加载草稿详情失败：${errorMessage(err)}`)
      setEditorOpen(false)
    } finally {
      setLoadingEditorSource(false)
    }
  }

  async function submitEditor() {
    setSavingEditor(true)
    try {
      if (editorMode === 'create') {
        const payloads = editorArticles.map((art, idx) => editorStateToPayload(art, `第 ${idx + 1} 篇`))
        const res = await api.addDraft(payloads)
        messageApi.success(`${res.message}（media_id: ${res.media_id}）`)
        if (remoteCount !== null) setRemoteCount(remoteCount + 1)
      } else {
        const current = editorArticles[editorActiveIndex]
        const payload = editorStateToPayload(current, `第 ${editorActiveIndex + 1} 篇`)
        const res = await api.updateDraft(editorMediaId, editorActiveIndex, payload)
        messageApi.success(res.message)
      }
      setEditorOpen(false)
      await loadLocalDrafts()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setSavingEditor(false)
    }
  }

  async function handleDelete(mediaId: string) {
    setDeletingId(mediaId)
    try {
      const res = await api.deleteDraft(mediaId, true)
      messageApi.success(res.message)
      if (remoteCount !== null && remoteCount > 0) setRemoteCount(remoteCount - 1)
      if (detailDraft?.media_id === mediaId) setDetailOpen(false)
      await loadLocalDrafts()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setDeletingId(null)
    }
  }

  function copyText(text: string) {
    navigator.clipboard?.writeText(text)
      .then(() => messageApi.success('已复制 media_id'))
      .catch(() => messageApi.info(text))
  }

  const columns: TableColumnsType<Draft> = [
    {
      title: '草稿标题',
      dataIndex: 'title',
      render: (_, record) => (
        <div className="draft-title-cell">
          <div className="draft-title-line">
            <a onClick={() => openDetail(record.media_id)} className="draft-link">
              {record.title || '无标题'}
            </a>
            <Tag color={record.article_type === 'newspic' ? 'blue' : 'green'}>
              {record.article_type === 'newspic' ? '图片' : '图文'}
            </Tag>
            {(record.article_count ?? 1) > 1 && <Tag>{record.article_count} 篇</Tag>}
            {record.has_content ? <Tag color="cyan">含正文</Tag> : <Tag>仅摘要</Tag>}
          </div>
          {record.digest && <div className="draft-digest">{record.digest}</div>}
        </div>
      ),
    },
    { title: '作者', dataIndex: 'author', width: 120, render: author => author || '—' },
    { title: '更新时间', dataIndex: 'update_time', width: 175, render: formatTime },
    {
      title: 'media_id',
      dataIndex: 'media_id',
      width: 210,
      render: (id: string) => (
        <Space size={4}>
          <code className="media-id-code" title={id}>{id.length > 20 ? `${id.slice(0, 12)}…${id.slice(-6)}` : id}</code>
          <Tooltip title="复制 media_id">
            <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => copyText(id)} />
          </Tooltip>
        </Space>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 195,
      render: (_, record) => (
        <Space size={4}>
          <Button size="small" type="link" icon={<EyeOutlined />} onClick={() => openDetail(record.media_id)}>
            详情
          </Button>
          <Button size="small" type="link" icon={<EditOutlined />} onClick={() => openEditEditor(record)}>
            编辑
          </Button>
          <Popconfirm
            title="永久删除草稿？"
            description="该操作会调用微信 draft/delete 接口且无法撤销，确认删除？"
            okText="确认删除"
            cancelText="取消"
            okButtonProps={{ danger: true, loading: deletingId === record.media_id }}
            onConfirm={() => handleDelete(record.media_id)}
          >
            <Button size="small" type="link" danger icon={<DeleteOutlined />} loading={deletingId === record.media_id}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  const detailItems = detailDraft?.news_item ?? []
  const activeDetailArticle = detailItems[detailArticleIndex] ?? detailItems[0]

  return (
    <>
      {contextHolder}

      <div className="draft-stats-grid">
        <Card size="small" title="微信草稿总数" extra={<code>draft/count</code>}>
          <div className="stat-row">
            <span className="stat-value">{remoteCount === null ? '—' : remoteCount}</span>
            <Button size="small" icon={<ReloadOutlined />} loading={loadingCount} onClick={refreshWechatCount}>
              实时查询
            </Button>
          </div>
          <div className="stat-caption">调用微信接口统计草稿箱实时总数</div>
        </Card>

        <Card size="small" title="本地缓存草稿" extra={<code>SQLite</code>}>
          <div className="stat-row">
            <span className="stat-value">{localTotal}</span>
            <Button size="small" type="primary" ghost icon={<CloudSyncOutlined />} onClick={() => setSyncModalOpen(true)}>
              全量同步
            </Button>
          </div>
          <div className="stat-caption">基于 draft/count + draft/batchget 分页拉取</div>
        </Card>

        <Card size="small" title="草稿箱开关" extra={<Tag color="default">官方已废弃</Tag>}>
          <div className="stat-row">
            <span className="stat-status">
              {switchInfo === null ? (
                <Tag>未查询</Tag>
              ) : switchInfo.is_open === true ? (
                <Tag color="success">已开启</Tag>
              ) : switchInfo.is_open === false ? (
                <Tag color="warning">已关闭</Tag>
              ) : (
                <Tag>已返回</Tag>
              )}
            </span>
            <Space size={6}>
              <Button size="small" loading={loadingSwitch} onClick={checkSwitchStatus}>
                查询状态
              </Button>
              <Button size="small" icon={<SettingOutlined />} onClick={() => setSwitchModalOpen(true)}>
                设置
              </Button>
            </Space>
          </div>
          <div className="stat-caption">对应 <code>draft/switch</code>，微信现已全量开放</div>
        </Card>
      </div>

      <Card
        className="records"
        title={
          <Space>
            <FileTextOutlined />
            <span>草稿列表</span>
          </Space>
        }
        extra={
          <Space wrap>
            <Input
              allowClear
              size="small"
              prefix={<SearchOutlined />}
              placeholder="搜索标题 / 作者 / media_id"
              value={keyword}
              onChange={e => setKeyword(e.target.value)}
              onPressEnter={() => loadLocalDrafts(keyword)}
              style={{ width: 220 }}
            />
            <Button size="small" icon={<CloudDownloadOutlined />} onClick={() => setFetchModalOpen(true)}>
              按 ID 拉取
            </Button>
            <Button size="small" icon={<ReloadOutlined />} loading={loadingList} onClick={() => loadLocalDrafts(keyword)}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreateEditor}>
              新建草稿
            </Button>
          </Space>
        }
      >
        {listError && <Alert showIcon type="error" title={listError} style={{ margin: 16 }} />}
        <Table<Draft>
          columns={columns}
          rowKey="media_id"
          dataSource={items}
          loading={loadingList}
          pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
          scroll={{ x: 820 }}
          locale={{
            emptyText: loadingList || listError ? null : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无本地草稿，可点击「全量同步」或「新建草稿」" />
            ),
          }}
        />
      </Card>

      {/* Sync All Modal */}
      <Modal
        title="全量同步微信草稿箱"
        open={syncModalOpen}
        onCancel={() => setSyncModalOpen(false)}
        onOk={runSync}
        okText="开始同步"
        confirmLoading={syncing}
      >
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            title="将先调用 draft/count 获取总数，再按每页 20 条循环调用 draft/batchget 同步至本地 SQLite。"
          />
          <Checkbox checked={syncIncludeContent} onChange={e => setSyncIncludeContent(e.target.checked)}>
            同时拉取完整正文 HTML（no_content=0，便于本地预览和直接编辑）
          </Checkbox>
          <Checkbox checked={syncPruneMissing} onChange={e => setSyncPruneMissing(e.target.checked)}>
            清理本地已失效草稿（删除微信草稿箱中已不存在的本地缓存记录）
          </Checkbox>
        </Space>
      </Modal>

      {/* Fetch By media_id Modal (draft/get) */}
      <Modal
        title="按 media_id 获取微信草稿详情（draft/get）"
        open={fetchModalOpen}
        onCancel={() => setFetchModalOpen(false)}
        onOk={fetchSingleDraftById}
        okText="拉取并保存"
        confirmLoading={fetchingById}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <div className="field-hint">输入微信草稿箱中的草稿 media_id，系统将调用 <code>cgi-bin/draft/get</code> 获取完整内容并写入本地缓存。</div>
          <Input
            value={fetchMediaId}
            onChange={e => setFetchMediaId(e.target.value)}
            onPressEnter={fetchSingleDraftById}
            placeholder="请输入草稿 media_id"
          />
        </Space>
      </Modal>

      {/* Draft Switch Modal (draft/switch) */}
      <Modal
        title="草稿箱开关设置（draft/switch）"
        open={switchModalOpen}
        onCancel={() => setSwitchModalOpen(false)}
        footer={[
          <Button key="cancel" onClick={() => setSwitchModalOpen(false)}>取消</Button>,
          <Button key="check" loading={loadingSwitch} onClick={checkSwitchStatus}>仅查询状态（checkonly=1）</Button>,
          <Button key="enable" type="primary" danger loading={enablingSwitch} onClick={confirmEnableSwitch}>
            确认开启开关（不可逆）
          </Button>,
        ]}
      >
        <Alert
          type="warning"
          showIcon
          title="官方接口状态提示"
          description="微信官方文档已标注 draft/switch 接口废弃，草稿箱和发布功能现已全量开放。开启草稿箱开关后不可逆转，通常无需手动开启；建议优先使用「仅查询状态」。"
        />
      </Modal>

      {/* Detail Drawer (draft/get) */}
      <Drawer
        title={detailDraft ? `草稿详情 · ${detailDraft.title || '无标题'}` : '草稿详情'}
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        size="large"
        extra={
          detailDraft && (
            <Space>
              <Button
                size="small"
                icon={<CloudDownloadOutlined />}
                loading={loadingDetail}
                onClick={() => openDetail(detailDraft.media_id, true)}
              >
                从微信同步详情
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<EditOutlined />}
                onClick={() => {
                  setDetailOpen(false)
                  openEditEditor(detailDraft)
                }}
              >
                编辑
              </Button>
            </Space>
          )
        }
      >
        {loadingDetail && !detailDraft ? (
          <div className="waiting"><Spin />正在加载草稿详情…</div>
        ) : !detailDraft ? (
          <Empty description="暂无详情" />
        ) : (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions size="small" column={2} bordered items={[
              { key: 'id', label: 'media_id', span: 2, children: <code>{detailDraft.media_id}</code> },
              { key: 'updated', label: '更新时间', children: formatTime(detailDraft.update_time) },
              { key: 'count', label: '子文章数', children: `${detailItems.length} 篇` },
            ]} />

            {detailItems.length > 1 && (
              <Tabs
                size="small"
                activeKey={String(detailArticleIndex)}
                onChange={key => setDetailArticleIndex(Number(key))}
                items={detailItems.map((art, idx) => ({
                  key: String(idx),
                  label: `第 ${idx + 1} 篇：${art.title ? art.title.slice(0, 12) : '无标题'}`,
                }))}
              />
            )}

            {activeDetailArticle ? (
              <>
                <Descriptions size="small" column={2} items={[
                  { key: 'type', label: '类型', children: activeDetailArticle.article_type === 'newspic' ? '图片消息 (newspic)' : '图文消息 (news)' },
                  { key: 'author', label: '作者', children: activeDetailArticle.author || '—' },
                  { key: 'thumb', label: '封面素材 ID', span: 2, children: activeDetailArticle.thumb_media_id ? <code>{activeDetailArticle.thumb_media_id}</code> : '—' },
                  { key: 'digest', label: '摘要', span: 2, children: activeDetailArticle.digest || '—' },
                  { key: 'comment', label: '评论设置', span: 2, children: activeDetailArticle.need_open_comment ? (activeDetailArticle.only_fans_can_comment ? '开启（仅粉丝可评）' : '开启（所有人可评）') : '关闭' },
                  { key: 'src', label: '原文链接', span: 2, children: activeDetailArticle.content_source_url || '—' },
                ]} />

                {!activeDetailArticle.content ? (
                  <Alert
                    type="info"
                    showIcon
                    title="本地缓存未包含正文内容（可能是拉取列表时勾选了「不返回正文」），请点击右上角「从微信同步详情」调用 draft/get 获取完整正文。"
                  />
                ) : (
                  <iframe
                    title="草稿安全预览"
                    className="preview-frame preview-frame-tall"
                    sandbox=""
                    srcDoc={buildPreviewDoc(activeDetailArticle)}
                  />
                )}

                <details>
                  <summary>查看当前文章 JSON</summary>
                  <pre>{JSON.stringify(activeDetailArticle, null, 2)}</pre>
                </details>
              </>
            ) : (
              <Empty description="该草稿暂无文章条目" />
            )}
          </Space>
        )}
      </Drawer>

      {/* Create / Update Editor Drawer */}
      <Drawer
        title={editorMode === 'create' ? '新建微信草稿（draft/add）' : `编辑微信草稿（draft/update）`}
        open={editorOpen}
        onClose={() => setEditorOpen(false)}
        size="large"
        extra={
          <Space>
            <Button onClick={() => setEditorOpen(false)}>取消</Button>
            <Button type="primary" loading={savingEditor} disabled={loadingEditorSource} onClick={submitEditor}>
              {editorMode === 'create' ? '提交到微信草稿箱' : `保存第 ${editorActiveIndex + 1} 篇`}
            </Button>
          </Space>
        }
      >
        {loadingEditorSource ? (
          <div className="waiting"><Spin />正在从微信加载完整草稿内容…</div>
        ) : (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            {editorMode === 'edit' && (
              <Alert
                type="info"
                showIcon
                title={<span>正在修改草稿 <code>{editorMediaId}</code>（微信 <code>draft/update</code> 每次更新指定 <code>index</code> 的单篇子文章）</span>}
              />
            )}

            <div className="article-tabs-bar">
              <Space wrap>
                {editorArticles.map((art, idx) => (
                  <Tag.CheckableTag
                    key={idx}
                    checked={editorActiveIndex === idx}
                    onChange={() => setEditorActiveIndex(idx)}
                  >
                    第 {idx + 1} 篇{art.title ? ` · ${art.title.slice(0, 8)}` : ''}
                  </Tag.CheckableTag>
                ))}
                {editorMode === 'create' && editorArticles.length < 8 && (
                  <Button
                    size="small"
                    type="dashed"
                    icon={<PlusOutlined />}
                    onClick={() => {
                      const next = [...editorArticles, emptyArticle()]
                      setEditorArticles(next)
                      setEditorActiveIndex(next.length - 1)
                    }}
                  >
                    添加子文章（最多 8 篇）
                  </Button>
                )}
                {editorMode === 'create' && editorArticles.length > 1 && (
                  <Button
                    size="small"
                    danger
                    type="text"
                    icon={<DeleteOutlined />}
                    onClick={() => {
                      const next = editorArticles.filter((_, i) => i !== editorActiveIndex)
                      setEditorArticles(next)
                      setEditorActiveIndex(Math.max(0, editorActiveIndex - 1))
                    }}
                  >
                    移除当前篇
                  </Button>
                )}
              </Space>
            </div>

            {editorArticles[editorActiveIndex] && (
              <ArticleFormFields
                value={editorArticles[editorActiveIndex]}
                onChange={updated => {
                  const next = [...editorArticles]
                  next[editorActiveIndex] = updated
                  setEditorArticles(next)
                }}
              />
            )}
          </Space>
        )}
      </Drawer>
    </>
  )
}
