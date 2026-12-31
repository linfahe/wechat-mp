import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  Alert, Badge, Button, Card, Checkbox, Divider, Empty, Input, Modal,
  Popconfirm, Radio, Segmented, Select, Space, Spin, Switch, Table, Tabs, Tag,
  Tooltip, message, type TableColumnsType,
} from 'antd'
import {
  ArrowLeftOutlined, BranchesOutlined, BulbOutlined, CameraOutlined,
  CheckCircleOutlined, CloudUploadOutlined, CopyOutlined, DeleteOutlined,
  EditOutlined, ExclamationCircleOutlined, EyeOutlined, FileTextOutlined,
  HistoryOutlined, MobileOutlined, PictureOutlined, PlusOutlined, RedoOutlined,
  ReloadOutlined, RobotOutlined, RollbackOutlined, SafetyCertificateOutlined,
  SaveOutlined, SearchOutlined, SendOutlined, SyncOutlined, ThunderboltOutlined,
} from '@ant-design/icons'
import {
  api, errorMessage,
  type CoverPromptCandidate, type DigestCandidate, type TitleCandidate,
  type WritingArticle, type WritingMeta, type WritingOutlineData,
  type WritingOutlineSection, type WritingRevision, type WritingTask,
} from './api'
import { hasMermaid, useMermaid } from './useMermaid'

interface ArticleEditorState {
  draft_name: string
  title: string
  subtitle: string
  author: string
  digest: string
  topic: string
  idea_notes: string
  tagsText: string
  audience: string
  tone: string
  target_length: 'short' | 'medium' | 'long'
  research_notes: string
  style_constraints: string
  outline: WritingOutlineSection[]
  content_markdown: string
  content_html: string
  autoLayout?: boolean
  theme: string
  cover_prompt: string
  thumb_media_id: string
  content_source_url: string
  need_open_comment: boolean
  only_fans_can_comment: boolean
}

interface NewDraftFormState {
  draft_name: string
  topic: string
  idea_notes: string
  tagsText: string
  author: string
  tone: string
  target_length: 'short' | 'medium' | 'long'
  model_id?: number
}

const TONE_PRESETS = ['深度解析', '实用干货', '故事叙事', '热点评论', '轻松科普']
const COVER_STYLE_PRESETS = ['极简3D质感', '现代扁平插画', '电影感胶片摄影', '科技光影未来感', '杂志编辑拼贴', '温暖手绘水彩']
const REWRITE_PRESETS = [
  '精简每段长度至 2-3 句，增强手机端阅读节奏感',
  '强化开头钩子与结尾互动提问，提升完读率',
  '补充更具体的实操步骤与场景化案例，增强说服力',
  '语气更克制专业，去掉空泛套话和感叹号堆砌',
]
const REWRITE_MODES = [
  { value: 'polish', label: '润色打磨' },
  { value: 'expand', label: '扩写深化' },
  { value: 'condense', label: '精简干货' },
  { value: 'restyle', label: '换风格重塑' },
  { value: 'fix_review', label: '按审校修复' },
]

const STATUS_META: Record<string, { label: string; color: string }> = {
  idea: { label: '构思中', color: 'default' },
  outlined: { label: '已出提纲', color: 'blue' },
  drafting: { label: '创作中', color: 'cyan' },
  waiting_review: { label: '待审校', color: 'orange' },
  approved: { label: '已通过', color: 'green' },
  draft_saved: { label: '已存微信草稿', color: 'success' },
  failed: { label: '失败', color: 'error' },
}

const REVIEW_META: Record<string, { label: string; color: string }> = {
  unreviewed: { label: '未审校', color: 'default' },
  reviewing: { label: '审校中', color: 'processing' },
  needs_revision: { label: '建议修改', color: 'warning' },
  approved: { label: '审校通过', color: 'success' },
}

const REVISION_ACTION_META: Record<string, { label: string; color: string }> = {
  generate: { label: '首次创作', color: 'green' },
  regenerate: { label: '重新创作', color: 'purple' },
  rewrite: { label: '迭代优化', color: 'blue' },
  manual_edit: { label: '手动快照', color: 'cyan' },
  restore: { label: '版本回滚', color: 'gold' },
}

const SEVERITY_COLOR: Record<string, string> = {
  low: 'default',
  medium: 'gold',
  high: 'orange',
  critical: 'red',
}

const TASK_TYPE_LABEL: Record<string, string> = {
  'article.outline': '生成提纲',
  'article.write': '首次创作',
  'article.regenerate': '重新创作',
  'article.rewrite': '迭代优化',
  'article.generate_title': 'AI 生成标题',
  'article.generate_digest': 'AI 生成摘要',
  'article.generate_cover_prompt': 'AI 封面提示词',
  'article.review': 'AI 审校',
  'article.submit_draft': '提交草稿箱',
}

function parseTagsText(raw: string): string[] {
  return raw
    .replace(/，/g, ',')
    .split(',')
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, 10)
}

function emptyEditor(): ArticleEditorState {
  return {
    draft_name: '',
    title: '',
    subtitle: '',
    author: '',
    digest: '',
    topic: '',
    idea_notes: '',
    tagsText: '',
    audience: '',
    tone: '深度解析',
    target_length: 'medium',
    research_notes: '',
    style_constraints: '',
    outline: [],
    content_markdown: '',
    content_html: '',
    theme: 'wechat_clean',
    cover_prompt: '',
    thumb_media_id: '',
    content_source_url: '',
    need_open_comment: false,
    only_fans_can_comment: false,
  }
}

function articleToEditor(article: WritingArticle): ArticleEditorState {
  const targetLength =
    article.target_length === 'short' || article.target_length === 'long'
      ? article.target_length
      : 'medium'
  return {
    draft_name: article.draft_name || '',
    title: article.title || '',
    subtitle: article.subtitle || '',
    author: article.author || '',
    digest: article.digest || '',
    topic: article.topic || '',
    idea_notes: article.idea_notes || '',
    tagsText: (article.tags || []).join(', '),
    audience: article.audience || '',
    tone: article.tone || '',
    target_length: targetLength,
    research_notes: article.research_notes || '',
    style_constraints: article.style_constraints || '',
    outline: Array.isArray(article.outline) ? article.outline : [],
    content_markdown: article.content_markdown || '',
    content_html: article.content_html || '',
    theme: article.theme || 'wechat_clean',
    cover_prompt: article.cover_prompt || '',
    thumb_media_id: article.thumb_media_id || '',
    content_source_url: article.content_source_url || '',
    need_open_comment: Boolean(article.need_open_comment),
    only_fans_can_comment: Boolean(article.only_fans_can_comment),
  }
}

function formatDateTime(value: string) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function buildPhonePreviewDoc(title: string, author: string, contentHtml: string) {
  const escape = (text: string) =>
    text.replace(/[<>&"]/g, ch => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' }[ch] || ch))
  const safeTitle = escape(title || '未命名公众号文章')
  const safeAuthor = escape(author || '')
  const body = contentHtml.trim() || '<p style="color:#88999a;text-align:center;margin-top:48px;">暂无正文内容，请在左侧选择模型并点击「AI 创作初稿」</p>'
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<style>
  body { margin: 0; padding: 18px 16px 32px; background: #ffffff; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; color: #222; }
  h1.wx-title { font-size: 21px; line-height: 1.42; font-weight: 700; margin: 0 0 10px; color: #1a1a1a; }
  .wx-meta { font-size: 13px; color: #8c8c8c; margin-bottom: 20px; display: flex; gap: 10px; align-items: center; }
  .wx-meta .wx-author { color: #576b95; font-weight: 500; }
  img { max-width: 100%; height: auto; border-radius: 6px; }
</style>
</head>
<body>
  <h1 class="wx-title">${safeTitle}</h1>
  <div class="wx-meta">
    ${safeAuthor ? `<span class="wx-author">${safeAuthor}</span>` : '<span>微信公众号预览</span>'}
    <span>刚刚</span>
  </div>
  <article>${body}</article>
</body>
</html>`
}

export function Writing() {
  const [messageApi, contextHolder] = message.useMessage()
  const [searchParams, setSearchParams] = useSearchParams()
  const urlArticleId = useMemo(() => {
    const raw = searchParams.get('id')
    if (!raw) return null
    const parsed = Number(raw)
    return Number.isInteger(parsed) && parsed > 0 ? parsed : null
  }, [searchParams])

  // Meta & models
  const [meta, setMeta] = useState<WritingMeta | null>(null)
  const [loadingMeta, setLoadingMeta] = useState(true)
  const [selectedModelId, setSelectedModelId] = useState<number | undefined>(undefined)

  // Articles list (entry view)
  const [articles, setArticles] = useState<WritingArticle[]>([])
  const [loadingList, setLoadingList] = useState(true)
  const [searchKeyword, setSearchKeyword] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  // Create new draft modal
  const [createModalOpen, setCreateModalOpen] = useState(false)
  const [creatingDraft, setCreatingDraft] = useState(false)
  const [newDraftForm, setNewDraftForm] = useState<NewDraftFormState>({
    draft_name: '',
    topic: '',
    idea_notes: '',
    tagsText: '',
    author: '',
    tone: '深度解析',
    target_length: 'medium',
  })

  // Active draft studio state
  const [activeArticle, setActiveArticle] = useState<WritingArticle | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [tasks, setTasks] = useState<WritingTask[]>([])
  const [revisions, setRevisions] = useState<WritingRevision[]>([])
  const [form, setForm] = useState<ArticleEditorState>(emptyEditor())
  const [leftTab, setLeftTab] = useState<'compose' | 'iterate'>('compose')
  const [rightTab, setRightTab] = useState<'markdown' | 'preview' | 'html' | 'review' | 'revisions' | 'tasks'>('markdown')

  // Outline & iterate controls
  const [outlineMeta, setOutlineMeta] = useState<WritingOutlineData | null>(null)
  const [rewriteMode, setRewriteMode] = useState<string>('polish')
  const [rewriteInstruction, setRewriteInstruction] = useState('')

  // Regenerate modal
  const [regenModalOpen, setRegenModalOpen] = useState(false)
  const [regenHint, setRegenHint] = useState('')

  // AI Title & Digest modals
  const [titleModalOpen, setTitleModalOpen] = useState(false)
  const [titleRequirement, setTitleRequirement] = useState('')
  const [generatingTitle, setGeneratingTitle] = useState(false)
  const [titleCandidates, setTitleCandidates] = useState<TitleCandidate[]>([])

  const [digestModalOpen, setDigestModalOpen] = useState(false)
  const [digestRequirement, setDigestRequirement] = useState('')
  const [generatingDigest, setGeneratingDigest] = useState(false)
  const [digestCandidates, setDigestCandidates] = useState<DigestCandidate[]>([])

  const [coverModalOpen, setCoverModalOpen] = useState(false)
  const [coverAspectRatio, setCoverAspectRatio] = useState<'2.35:1' | '1:1' | '16:9'>('2.35:1')
  const [coverVisualStyle, setCoverVisualStyle] = useState('')
  const [coverRequirement, setCoverRequirement] = useState('')
  const [generatingCover, setGeneratingCover] = useState(false)
  const [coverCandidates, setCoverCandidates] = useState<CoverPromptCandidate[]>([])

  // Revision preview modal
  const [previewRevision, setPreviewRevision] = useState<WritingRevision | null>(null)
  const [restoringRevisionId, setRestoringRevisionId] = useState<number | null>(null)

  // Snapshot modal
  const [snapshotModalOpen, setSnapshotModalOpen] = useState(false)
  const [snapshotNote, setSnapshotNote] = useState('')

  // Busy flags
  const [saving, setSaving] = useState(false)
  const [generatingOutline, setGeneratingOutline] = useState(false)
  const [generatingArticle, setGeneratingArticle] = useState(false)
  const [rewriting, setRewriting] = useState(false)
  const [reviewing, setReviewing] = useState(false)
  const [renderingHtml, setRenderingHtml] = useState(false)
  const [lastWarnings, setLastWarnings] = useState<string[]>([])

  // Submit to WeChat Drafts modal
  const [submitModalOpen, setSubmitModalOpen] = useState(false)
  const [submitMode, setSubmitMode] = useState<'add' | 'update'>('add')
  const [submitConfirmed, setSubmitConfirmed] = useState(false)
  const [submitImages, setSubmitImages] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)
  const [submitResult, setSubmitResult] = useState<{ media_id: string; message: string } | null>(null)

  const loadMeta = useCallback(async () => {
    setLoadingMeta(true)
    try {
      const res = await api.writingMeta()
      setMeta(res)
      setSelectedModelId(prev => {
        if (prev && res.models.some(m => m.id === prev)) return prev
        return res.default_model_id ?? res.models[0]?.id
      })
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setLoadingMeta(false)
    }
  }, [messageApi])

  const loadArticles = useCallback(async (q = searchKeyword, status = statusFilter) => {
    setLoadingList(true)
    try {
      const res = await api.writingArticles({ limit: 100, q: q.trim() || undefined, status: status || undefined })
      setArticles(res.items)
      return res.items
    } catch (err) {
      messageApi.error(errorMessage(err))
      return []
    } finally {
      setLoadingList(false)
    }
  }, [searchKeyword, statusFilter, messageApi])

  const loadArticleDetail = useCallback(async (articleId: number) => {
    setLoadingDetail(true)
    try {
      const res = await api.writingArticleDetail(articleId)
      setActiveArticle(res.article)
      setTasks(res.tasks)
      setRevisions(res.revisions)
      setForm(articleToEditor(res.article))
      if (res.article.model_id) {
        setSelectedModelId(prev => res.article.model_id ?? prev)
      }
      setOutlineMeta(null)
      setTitleCandidates([])
      setDigestCandidates([])
      setCoverCandidates(res.article.cover_prompts || [])
      setLastWarnings([])
      setSubmitResult(null)
    } catch (err) {
      messageApi.error(errorMessage(err))
      setSearchParams({})
    } finally {
      setLoadingDetail(false)
    }
  }, [messageApi, setSearchParams])

  useEffect(() => {
    loadMeta()
    loadArticles('', '')
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (urlArticleId) {
      loadArticleDetail(urlArticleId)
    } else {
      setActiveArticle(null)
      setTasks([])
      setRevisions([])
      setForm(emptyEditor())
    }
  }, [urlArticleId, loadArticleDetail])

  const layout = useMermaid(form)
  const revisionLayout = useMermaid(previewRevision)
  const html = form.autoLayout ? layout.template : form.content_html
  const htmlByteSize = useMemo(() => new TextEncoder().encode(html).length, [html])
  const diagramCount = Object.keys(layout.images).length
  const markdownCharCount = useMemo(() => form.content_markdown.replace(/\s+/g, '').length, [form.content_markdown])
  const isBusyAI =
    generatingOutline || generatingArticle || rewriting || reviewing || generatingTitle || generatingDigest || generatingCover
  const hasModels = (meta?.models.length || 0) > 0

  function enterDraft(articleId: number) {
    setSearchParams({ id: String(articleId) })
    setLeftTab('compose')
    setRightTab('markdown')
  }

  function backToList() {
    setSearchParams({})
    loadArticles()
  }

  function openNewDraftModal() {
    setNewDraftForm({
      draft_name: '',
      topic: '',
      idea_notes: '',
      tagsText: '',
      author: '',
      tone: '深度解析',
      target_length: 'medium',
      model_id: selectedModelId,
    })
    setCreateModalOpen(true)
  }

  async function handleCreateDraft() {
    if (!newDraftForm.draft_name.trim()) {
      messageApi.warning('请填写草稿名称')
      return
    }
    setCreatingDraft(true)
    try {
      const res = await api.createWritingArticle({
        draft_name: newDraftForm.draft_name.trim(),
        topic: newDraftForm.topic.trim(),
        idea_notes: newDraftForm.idea_notes,
        tags: parseTagsText(newDraftForm.tagsText),
        author: newDraftForm.author.trim(),
        tone: newDraftForm.tone,
        target_length: newDraftForm.target_length,
        model_id: newDraftForm.model_id ?? selectedModelId ?? null,
      })
      setCreateModalOpen(false)
      messageApi.success(res.message)
      await loadArticles()
      enterDraft(res.article.id)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setCreatingDraft(false)
    }
  }

  function buildUpdatePayload(extra?: { rerender_html?: boolean; save_snapshot?: boolean; snapshot_note?: string }) {
    if (!activeArticle) throw new Error('未选中草稿文章')
    return {
      id: activeArticle.id,
      draft_name: form.draft_name.trim() || activeArticle.draft_name,
      title: form.title,
      subtitle: form.subtitle,
      author: form.author,
      digest: form.digest,
      topic: form.topic,
      idea_notes: form.idea_notes,
      tags: parseTagsText(form.tagsText),
      audience: form.audience,
      tone: form.tone,
      target_length: form.target_length,
      research_notes: form.research_notes,
      style_constraints: form.style_constraints,
      outline: form.outline,
      content_markdown: form.content_markdown,
      content_html: html,
      theme: form.theme,
      model_id: selectedModelId ?? activeArticle.model_id,
      cover_prompt: form.cover_prompt,
      thumb_media_id: form.thumb_media_id,
      content_source_url: form.content_source_url,
      need_open_comment: form.need_open_comment,
      only_fans_can_comment: form.only_fans_can_comment,
      ...extra,
    }
  }

  async function saveCurrentArticle(options: {
    rerenderHtml?: boolean
    saveSnapshot?: boolean
    snapshotNote?: string
    silent?: boolean
  } = {}): Promise<WritingArticle | null> {
    if (!activeArticle) return null
    setSaving(true)
    try {
      const res = await api.updateWritingArticle(
        buildUpdatePayload({
          rerender_html: Boolean(options.rerenderHtml || (form.autoLayout && !html && form.content_markdown.trim())),
          save_snapshot: Boolean(options.saveSnapshot),
          snapshot_note: options.snapshotNote,
        }),
      )
      setActiveArticle(res.article)
      setRevisions(res.revisions)
      setForm(articleToEditor(res.article))
      if (!options.silent) messageApi.success(res.message)
      return res.article
    } catch (err) {
      messageApi.error(errorMessage(err))
      return null
    } finally {
      setSaving(false)
    }
  }

  async function handleSaveSnapshotConfirm() {
    const saved = await saveCurrentArticle({
      saveSnapshot: true,
      snapshotNote: snapshotNote.trim() || '手动微调保存快照',
    })
    if (saved) {
      setSnapshotModalOpen(false)
      setSnapshotNote('')
    }
  }

  async function handleRerenderHtml(nextTheme?: string) {
    const theme = nextTheme || form.theme
    if (!form.content_markdown.trim()) {
      setForm(prev => ({ ...prev, theme }))
      return
    }
    setRenderingHtml(true)
    try {
      const res = await api.renderWritingHtml({
        content_markdown: form.content_markdown,
        theme,
        subtitle: form.subtitle,
      })
      setForm(prev => ({ ...prev, theme, content_html: res.content_html, autoLayout: false }))
      if (activeArticle) {
        const saved = await api.updateWritingArticle({
          id: activeArticle.id,
          theme,
          content_markdown: form.content_markdown,
          subtitle: form.subtitle,
          content_html: res.content_html,
        })
        setActiveArticle(saved.article)
      }
      messageApi.success('已按微信排版主题刷新 HTML')
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setRenderingHtml(false)
    }
  }

  async function handleGenerateOutline() {
    if (!activeArticle) return
    if (!form.topic.trim() && !form.idea_notes.trim()) {
      messageApi.warning('请先填写选题方向或灵感备忘')
      return
    }
    if (!selectedModelId) {
      messageApi.warning('请先选择可用 AI 模型')
      return
    }
    setGeneratingOutline(true)
    setLastWarnings([])
    try {
      const res = await api.generateWritingOutline({
        article_id: activeArticle.id,
        model_id: selectedModelId,
        draft_name: form.draft_name,
        topic: form.topic.trim() || form.draft_name.trim(),
        idea_notes: form.idea_notes,
        tags: parseTagsText(form.tagsText),
        author: form.author,
        audience: form.audience,
        tone: form.tone,
        target_length: form.target_length,
        research_notes: form.research_notes,
        style_constraints: form.style_constraints,
        theme: form.theme,
      })
      if (res.article) {
        setActiveArticle(res.article)
        setForm(articleToEditor(res.article))
      }
      if (res.outline) setOutlineMeta(res.outline)
      if (res.tasks) setTasks(res.tasks)
      if (res.warnings?.length) setLastWarnings(res.warnings)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setGeneratingOutline(false)
    }
  }

  async function runGenerateArticle(isRegenerate: boolean, hint = '') {
    if (!activeArticle) return
    if (!form.topic.trim() && !form.idea_notes.trim()) {
      messageApi.warning('请先填写选题方向或灵感备忘')
      return
    }
    if (!selectedModelId) {
      messageApi.warning('请先选择可用 AI 模型')
      return
    }
    setGeneratingArticle(true)
    setLastWarnings([])
    try {
      const res = await api.generateWritingArticle({
        article_id: activeArticle.id,
        model_id: selectedModelId,
        draft_name: form.draft_name,
        topic: form.topic.trim() || form.draft_name.trim(),
        idea_notes: form.idea_notes,
        tags: parseTagsText(form.tagsText),
        preferred_title: isRegenerate ? '' : form.title,
        author: form.author,
        audience: form.audience,
        tone: form.tone,
        target_length: form.target_length,
        research_notes: form.research_notes,
        style_constraints: form.style_constraints,
        outline: form.outline,
        theme: form.theme,
        regenerate: isRegenerate,
        regenerate_hint: hint,
      })
      if (res.article) {
        setActiveArticle(res.article)
        setForm(articleToEditor(res.article))
      }
      if (res.revisions) setRevisions(res.revisions)
      if (res.tasks) setTasks(res.tasks)
      if (res.warnings?.length) setLastWarnings(res.warnings)
      setRegenModalOpen(false)
      setRegenHint('')
      setRightTab('preview')
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setGeneratingArticle(false)
    }
  }

  async function handleRewrite() {
    if (!activeArticle) return
    if (!rewriteInstruction.trim()) {
      messageApi.warning('请输入本轮二创/优化指令')
      return
    }
    if (!selectedModelId) {
      messageApi.warning('请先选择可用模型')
      return
    }
    const ensured = await saveCurrentArticle({ silent: true })
    if (!ensured) return

    setRewriting(true)
    setLastWarnings([])
    try {
      const res = await api.rewriteWritingArticle({
        article_id: ensured.id,
        instruction: rewriteInstruction,
        rewrite_mode: rewriteMode,
        model_id: selectedModelId,
      })
      if (res.article) {
        setActiveArticle(res.article)
        setForm(articleToEditor(res.article))
      }
      if (res.revisions) setRevisions(res.revisions)
      if (res.tasks) setTasks(res.tasks)
      if (res.warnings?.length) setLastWarnings(res.warnings)
      setRewriteInstruction('')
      setRightTab('preview')
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setRewriting(false)
    }
  }

  async function handleGenerateTitles() {
    if (!selectedModelId) {
      messageApi.warning('请先选择可用 AI 模型')
      return
    }
    setGeneratingTitle(true)
    try {
      const res = await api.generateWritingTitles({
        article_id: activeArticle?.id,
        model_id: selectedModelId,
        topic: form.topic || form.draft_name,
        idea_notes: form.idea_notes,
        title: form.title,
        content_markdown: form.content_markdown,
        tone: form.tone,
        audience: form.audience,
        extra_requirement: titleRequirement,
        count: 5,
      })
      setTitleCandidates(res.candidates)
      if (res.tasks) setTasks(res.tasks)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setGeneratingTitle(false)
    }
  }

  async function handleGenerateDigests() {
    if (!selectedModelId) {
      messageApi.warning('请先选择可用 AI 模型')
      return
    }
    setGeneratingDigest(true)
    try {
      const res = await api.generateWritingDigests({
        article_id: activeArticle?.id,
        model_id: selectedModelId,
        title: form.title || form.draft_name,
        topic: form.topic,
        idea_notes: form.idea_notes,
        content_markdown: form.content_markdown,
        tone: form.tone,
        extra_requirement: digestRequirement,
        count: 3,
      })
      setDigestCandidates(res.candidates)
      if (res.tasks) setTasks(res.tasks)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setGeneratingDigest(false)
    }
  }

  async function handleGenerateCoverPrompts() {
    if (!selectedModelId) {
      messageApi.warning('请先选择可用 AI 模型')
      return
    }
    setGeneratingCover(true)
    try {
      const res = await api.generateWritingCoverPrompts({
        article_id: activeArticle?.id,
        model_id: selectedModelId,
        title: form.title || form.draft_name,
        topic: form.topic,
        digest: form.digest,
        idea_notes: form.idea_notes,
        content_markdown: form.content_markdown,
        tone: form.tone,
        aspect_ratio: coverAspectRatio,
        visual_style: coverVisualStyle,
        extra_requirement: coverRequirement,
        count: 3,
      })
      setCoverCandidates(res.candidates)
      if (res.article) {
        setActiveArticle(res.article)
        setForm(prev => ({
          ...prev,
          cover_prompt: prev.cover_prompt.trim() ? prev.cover_prompt : (res.article?.cover_prompt || ''),
        }))
      }
      if (res.tasks) setTasks(res.tasks)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setGeneratingCover(false)
    }
  }

  async function applyCoverPrompt(promptText: string) {
    setForm(prev => ({ ...prev, cover_prompt: promptText }))
    if (activeArticle) {
      try {
        const saved = await api.updateWritingArticle({
          id: activeArticle.id,
          cover_prompt: promptText,
        })
        setActiveArticle(saved.article)
      } catch {
        // Local form state already updated; user can still save manually.
      }
    }
    messageApi.success('已采用为本文封面 AI 配图提示词')
  }

  function copyText(text: string, label = '已复制到剪贴板') {
    if (!text.trim()) return
    navigator.clipboard?.writeText(text)
      .then(() => messageApi.success(label))
      .catch(() => messageApi.info(text))
  }

  async function handleReview() {
    if (!activeArticle) return
    if (!form.content_markdown.trim()) {
      messageApi.warning('当前没有可审校的文章正文')
      return
    }
    if (!selectedModelId) {
      messageApi.warning('请先选择可用模型')
      return
    }
    const ensured = await saveCurrentArticle({ silent: true })
    if (!ensured) return

    setReviewing(true)
    try {
      const res = await api.reviewWritingArticle({
        article_id: ensured.id,
        model_id: selectedModelId,
      })
      if (res.article) setActiveArticle(res.article)
      if (res.tasks) setTasks(res.tasks)
      setRightTab('review')
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setReviewing(false)
    }
  }

  async function handleHumanApprove(approved: boolean) {
    if (!activeArticle) return
    try {
      const res = await api.approveWritingArticle(activeArticle.id, approved)
      setActiveArticle(res.article)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    }
  }

  async function handleRestoreRevision(revisionId: number) {
    if (!activeArticle) return
    setRestoringRevisionId(revisionId)
    try {
      const res = await api.restoreWritingRevision(activeArticle.id, revisionId)
      setActiveArticle(res.article)
      setRevisions(res.revisions)
      setForm(articleToEditor(res.article))
      setPreviewRevision(null)
      messageApi.success(res.message)
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setRestoringRevisionId(null)
    }
  }

  async function handleDeleteArticle(articleId: number) {
    try {
      const res = await api.deleteWritingArticle(articleId)
      messageApi.success(res.message)
      if (activeArticle?.id === articleId) {
        backToList()
      } else {
        await loadArticles()
      }
    } catch (err) {
      messageApi.error(errorMessage(err))
    }
  }

  function importReviewToRewrite() {
    const issues = activeArticle?.review?.issues || []
    const blockers = activeArticle?.review?.publish_blockers || []
    const lines: string[] = []
    blockers.forEach(b => lines.push(`- 解决阻塞项：${b}`))
    issues.forEach(i => lines.push(`- [${i.location}] ${i.message}${i.suggestion ? `（建议：${i.suggestion}）` : ''}`))
    if (!lines.length) {
      messageApi.info('当前没有可导入的审校问题')
      return
    }
    setRewriteMode('fix_review')
    setRewriteInstruction(`请针对以下审校意见进行优化修改：\n${lines.join('\n')}`)
    setLeftTab('iterate')
    messageApi.success('已将审校意见带入「二创 / 迭代优化」指令框')
  }

  async function openSubmitModal() {
    if (layout.pending || layout.error) {
      messageApi.warning(layout.error || '请等待图表生成完成')
      return
    }
    if (!form.title.trim()) {
      messageApi.warning('提交前请先填写或用 AI 生成文章标题')
      return
    }
    if (!html.trim() && !form.content_markdown.trim()) {
      messageApi.warning('提交前请先创作或填写文章正文')
      return
    }
    const ensured = await saveCurrentArticle({ rerenderHtml: !html.trim(), silent: true })
    if (!ensured) return
    setSubmitImages(layout.images)
    setSubmitMode(ensured.wechat_media_id ? 'update' : 'add')
    setSubmitConfirmed(false)
    setSubmitResult(null)
    setSubmitModalOpen(true)
  }

  async function handleSubmitToWechatDraft() {
    if (!activeArticle) return
    if (!submitConfirmed) {
      messageApi.warning('请先勾选人工确认复选框')
      return
    }
    if (!form.thumb_media_id.trim()) {
      messageApi.warning('请填写封面永久素材 ID（thumb_media_id）')
      return
    }
    setSubmitting(true)
    try {
      const res = await api.submitWritingToDraft({
        article_id: activeArticle.id,
        confirmed: true,
        mode: submitMode,
        title: form.title,
        author: form.author,
        digest: form.digest,
        thumb_media_id: form.thumb_media_id,
        content_source_url: form.content_source_url,
        need_open_comment: form.need_open_comment,
        only_fans_can_comment: form.only_fans_can_comment,
        content_html: form.content_html,
        mermaid_images: submitImages,
        theme: form.theme,
      })
      if (res.article) {
        setActiveArticle(res.article)
        setForm(articleToEditor(res.article))
      }
      if (res.tasks) setTasks(res.tasks)
      setSubmitResult({ media_id: res.media_id || '', message: res.message })
      messageApi.success(res.message)
      await loadMeta()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  function updateOutlineSection(index: number, patch: Partial<WritingOutlineSection>) {
    setForm(prev => {
      const next = [...prev.outline]
      next[index] = { ...next[index], ...patch }
      return { ...prev, outline: next }
    })
  }

  function copyMediaId(id: string) {
    navigator.clipboard?.writeText(id)
      .then(() => messageApi.success('已复制 media_id'))
      .catch(() => messageApi.info(id))
  }

  // ==================== VIEW 1: DRAFT PROJECTS LIST ====================
  if (!urlArticleId) {
    const listColumns: TableColumnsType<WritingArticle> = [
      {
        title: '草稿名称 / 选题',
        dataIndex: 'draft_name',
        render: (_, record) => (
          <div className="draft-title-cell">
            <div className="draft-title-line">
              <a className="draft-link" onClick={() => enterDraft(record.id)}>
                {record.draft_name}
              </a>
              {(record.tags || []).map(tag => (
                <Tag key={tag} style={{ marginInlineEnd: 0 }}>{tag}</Tag>
              ))}
            </div>
            <div className="draft-digest">
              {record.title ? `正式标题：${record.title}` : (record.topic || record.idea_notes || '尚无正式标题，点击进入完善 Idea 并创作')}
            </div>
          </div>
        ),
      },
      {
        title: '迭代版本',
        key: 'version',
        width: 120,
        render: (_, record) => (
          <Space size={4} wrap>
            <Tag color={record.version_number > 0 ? 'blue' : 'default'}>
              {record.version_number > 0 ? `v${record.version_number}` : '未成稿'}
            </Tag>
            {record.iteration_count > 1 && <span className="field-hint">{record.iteration_count} 创</span>}
          </Space>
        ),
      },
      {
        title: '状态',
        dataIndex: 'status',
        width: 155,
        render: (_, record) => {
          const st = STATUS_META[record.status] || STATUS_META.idea
          return (
            <Space size={4} wrap>
              <Tag color={st.color}>{st.label}</Tag>
              {record.wechat_media_id && (
                <Tooltip title={`已关联微信草稿：${record.wechat_media_id}`}>
                  <Tag color="cyan">已同步微信</Tag>
                </Tooltip>
              )}
            </Space>
          )
        },
      },
      {
        title: '创作模型',
        dataIndex: 'model_display_name',
        width: 150,
        render: (_, record) => (
          <span className="field-hint">{record.model_display_name || record.model_name || '—'}</span>
        ),
      },
      {
        title: '更新时间',
        dataIndex: 'updated_at',
        width: 170,
        render: formatDateTime,
      },
      {
        title: '操作',
        key: 'actions',
        width: 185,
        render: (_, record) => (
          <Space size={4}>
            <Button size="small" type="primary" ghost icon={<EditOutlined />} onClick={() => enterDraft(record.id)}>
              进入创作
            </Button>
            <Popconfirm
              title={`删除草稿「${record.draft_name}」？`}
              description="将删除该本地草稿及其所有历史版本，不会删除已提交到微信草稿箱的内容。"
              okText="确认删除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={() => handleDeleteArticle(record.id)}
            >
              <Button size="small" type="link" danger icon={<DeleteOutlined />}>
                删除
              </Button>
            </Popconfirm>
          </Space>
        ),
      },
    ]

    const ideaCount = articles.filter(a => a.status === 'idea' || a.status === 'outlined').length
    const readyCount = articles.filter(a => a.status === 'waiting_review' || a.status === 'approved').length
    const savedWechatCount = articles.filter(a => Boolean(a.wechat_media_id)).length

    return (
      <>
        {contextHolder}

        {!loadingMeta && !hasModels && (
          <Alert
            showIcon
            type="warning"
            title="尚未配置可用的 AI 模型"
            description={
              <Space wrap>
                <span>建议先在「模型管理」中添加模型地址与 API Key，再进入草稿进行 AI 创作。</span>
                <Link to="/models">
                  <Button size="small" type="primary" icon={<RobotOutlined />}>前往模型管理</Button>
                </Link>
              </Space>
            }
          />
        )}

        <div className="draft-stats-grid">
          <Card size="small" title="我的创作草稿" extra={<code>Idea → 成稿</code>}>
            <div className="stat-row">
              <span className="stat-value">{articles.length}</span>
              <Tag color="blue">构思 / 提纲 {ideaCount}</Tag>
            </div>
            <div className="stat-caption">先建草稿记录想法，进入后再进行初创、二创、三创打磨</div>
          </Card>

          <Card size="small" title="待审校 / 已确认" extra={<SafetyCertificateOutlined />}>
            <div className="stat-row">
              <span className="stat-value">{readyCount}</span>
              <Tag color="orange">支持重新创作与多版本回滚</Tag>
            </div>
            <div className="stat-caption">标题、摘要与正文均可随时用不同模型重新生成与微调</div>
          </Card>

          <Card size="small" title="已提交微信草稿箱" extra={<CloudUploadOutlined />}>
            <div className="stat-row">
              <span className="stat-value">{savedWechatCount}</span>
              <Link to="/drafts"><Button size="small" type="link">查看微信草稿箱</Button></Link>
            </div>
            <div className="stat-caption">已提交的文章仍可继续二创修改并一键更新微信草稿</div>
          </Card>
        </div>

        <Card
          className="records"
          title={
            <Space>
              <FileTextOutlined />
              <span>AI 写作草稿文章</span>
            </Space>
          }
          extra={
            <Space wrap>
              <Input
                allowClear
                size="small"
                prefix={<SearchOutlined />}
                placeholder="搜索草稿名称 / 标题 / Idea / 标签"
                value={searchKeyword}
                onChange={e => setSearchKeyword(e.target.value)}
                onPressEnter={() => loadArticles(searchKeyword, statusFilter)}
                style={{ width: 240 }}
              />
              <Select
                size="small"
                style={{ width: 130 }}
                value={statusFilter}
                onChange={val => {
                  setStatusFilter(val)
                  loadArticles(searchKeyword, val)
                }}
                options={[
                  { value: '', label: '全部状态' },
                  { value: 'idea', label: '构思中' },
                  { value: 'outlined', label: '已出提纲' },
                  { value: 'drafting', label: '创作中' },
                  { value: 'waiting_review', label: '待审校' },
                  { value: 'approved', label: '已通过' },
                  { value: 'draft_saved', label: '已存微信草稿' },
                ]}
              />
              <Button size="small" icon={<ReloadOutlined />} loading={loadingList} onClick={() => loadArticles()}>
                刷新
              </Button>
              <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openNewDraftModal}>
                新建草稿文章
              </Button>
            </Space>
          }
        >
          <Table<WritingArticle>
            columns={listColumns}
            rowKey="id"
            dataSource={articles}
            loading={loadingList}
            pagination={{ pageSize: 12, hideOnSinglePage: true, showSizeChanger: false }}
            scroll={{ x: 860 }}
            locale={{
              emptyText: loadingList ? null : (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description="还没有草稿文章，先创建一个草稿记录你的 Idea，然后进入开始创作"
                >
                  <Button type="primary" icon={<PlusOutlined />} onClick={openNewDraftModal}>
                    创建第一篇草稿文章
                  </Button>
                </Empty>
              ),
            }}
          />
        </Card>

        <Modal
          title="新建草稿文章"
          open={createModalOpen}
          width={600}
          okText="创建并进入创作"
          cancelText="取消"
          confirmLoading={creatingDraft}
          onCancel={() => setCreateModalOpen(false)}
          onOk={handleCreateDraft}
        >
          <div className="editor-fields">
            <div className="editor-field">
              <label>草稿名称<span className="required-star">*</span></label>
              <Input
                value={newDraftForm.draft_name}
                onChange={e => setNewDraftForm(prev => ({ ...prev, draft_name: e.target.value }))}
                placeholder="用于工作台管理的项目名，例如：AI写作工作流实践-第1期"
                maxLength={80}
                autoFocus
              />
              <div className="field-hint">草稿名称仅用于本地管理，正式推送的公众号标题可在进入后由 AI 生成或修改</div>
            </div>

            <div className="editor-field">
              <label>核心选题 / 方向（选填，可进入后继续完善）</label>
              <Input
                value={newDraftForm.topic}
                onChange={e => setNewDraftForm(prev => ({ ...prev, topic: e.target.value }))}
                placeholder="例如：个人开发者如何用多模型迭代打磨高质量公众号文章"
              />
            </div>

            <div className="editor-field">
              <label>初始 Idea / 灵感碎片（选填）</label>
              <Input.TextArea
                rows={3}
                value={newDraftForm.idea_notes}
                onChange={e => setNewDraftForm(prev => ({ ...prev, idea_notes: e.target.value }))}
                placeholder="随手记下你的想法、想表达的核心观点、痛点场景或参考线索…"
              />
            </div>

            <div className="two-columns">
              <div className="editor-field">
                <label>标签 / 专栏分类（逗号分隔）</label>
                <Input
                  value={newDraftForm.tagsText}
                  onChange={e => setNewDraftForm(prev => ({ ...prev, tagsText: e.target.value }))}
                  placeholder="例如：AI工作流, 效率工具"
                />
              </div>
              <div className="editor-field">
                <label>拟用作者</label>
                <Input
                  value={newDraftForm.author}
                  onChange={e => setNewDraftForm(prev => ({ ...prev, author: e.target.value }))}
                  placeholder="选填，公众号署名"
                  maxLength={32}
                />
              </div>
            </div>

            <div className="two-columns">
              <div className="editor-field">
                <label>写作风格</label>
                <Select
                  value={newDraftForm.tone}
                  onChange={tone => setNewDraftForm(prev => ({ ...prev, tone }))}
                  options={TONE_PRESETS.map(t => ({ value: t, label: t }))}
                />
              </div>
              <div className="editor-field">
                <label>篇幅目标</label>
                <Select
                  value={newDraftForm.target_length}
                  onChange={target_length => setNewDraftForm(prev => ({ ...prev, target_length }))}
                  options={[
                    { value: 'short', label: '短篇（800-1200 字）' },
                    { value: 'medium', label: '中篇（1500-2500 字）' },
                    { value: 'long', label: '长篇（2500-4000 字）' },
                  ]}
                />
              </div>
            </div>

            {hasModels && (
              <div className="editor-field">
                <label>默认创作模型</label>
                <Select<number>
                  value={newDraftForm.model_id ?? selectedModelId}
                  onChange={model_id => setNewDraftForm(prev => ({ ...prev, model_id }))}
                  options={(meta?.models || []).map(m => ({
                    value: m.id,
                    label: `${m.name} (${m.model_name})${m.is_default ? ' · 默认' : ''}`,
                  }))}
                />
              </div>
            )}
          </div>
        </Modal>
      </>
    )
  }

  // ==================== VIEW 2: DRAFT ARTICLE ITERATIVE STUDIO ====================
  const statusInfo = STATUS_META[activeArticle?.status || 'idea'] || STATUS_META.drafting
  const reviewInfo = REVIEW_META[activeArticle?.review_status || 'unreviewed'] || REVIEW_META.unreviewed
  const openQuestions = activeArticle?.open_questions || []
  const sources = activeArticle?.sources || []
  const reviewData = activeArticle?.review || {}
  const reviewIssues = reviewData.issues || []
  const publishBlockers = reviewData.publish_blockers || []
  const hasExistingContent = Boolean(form.content_markdown.trim())
  const nextIterationNum = (activeArticle?.iteration_count || 0) + 1
  const nextVersionNum = (activeArticle?.version_number || 0) + 1

  const taskColumns: TableColumnsType<WritingTask> = [
    {
      title: '任务',
      dataIndex: 'task_type',
      width: 120,
      render: type => <Tag>{TASK_TYPE_LABEL[type] || type}</Tag>,
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 85,
      render: status => (
        <Tag color={status === 'completed' ? 'success' : status === 'failed' ? 'error' : 'processing'}>
          {status === 'completed' ? '完成' : status === 'failed' ? '失败' : status}
        </Tag>
      ),
    },
    {
      title: '模型 / 提示词',
      key: 'model',
      width: 185,
      render: (_, row) => (
        <div className="field-hint">
          <div><code>{row.model_name || '—'}</code></div>
          {row.prompt_version && <div>{row.prompt_version}</div>}
        </div>
      ),
    },
    {
      title: '用量 / 耗时',
      key: 'usage',
      width: 135,
      render: (_, row) => {
        const total = row.token_usage?.total_tokens
        return (
          <div className="field-hint">
            <div>{total ? `${total} tokens` : '—'}</div>
            <div>{row.duration_ms ? `${(row.duration_ms / 1000).toFixed(1)}s` : '—'}</div>
          </div>
        )
      },
    },
    {
      title: '时间 / 详情',
      key: 'detail',
      render: (_, row) => (
        <div className="field-hint">
          <div>{formatDateTime(row.created_at)}</div>
          {row.error_message && <div style={{ color: '#cf1322' }}>{row.error_message}</div>}
        </div>
      ),
    },
  ]

  const revisionColumns: TableColumnsType<WritingRevision> = [
    {
      title: '版本',
      dataIndex: 'version_number',
      width: 80,
      render: v => <Tag color="blue">v{v}</Tag>,
    },
    {
      title: '动作 / 说明',
      key: 'action',
      render: (_, row) => {
        const metaItem = REVISION_ACTION_META[row.action_type] || { label: row.action_type, color: 'default' }
        return (
          <div className="draft-title-cell">
            <div className="draft-title-line">
              <Tag color={metaItem.color}>{metaItem.label}</Tag>
              <span style={{ fontWeight: 500 }}>{row.title || '无标题'}</span>
            </div>
            {row.note && <div className="field-hint">{row.note}</div>}
          </div>
        )
      },
    },
    {
      title: '模型 / 字数',
      key: 'meta',
      width: 165,
      render: (_, row) => (
        <div className="field-hint">
          <div>{row.model_display_name || row.model_name || '手动编辑'}</div>
          <div>约 {row.content_markdown.replace(/\s+/g, '').length} 字</div>
        </div>
      ),
    },
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 160,
      render: formatDateTime,
    },
    {
      title: '操作',
      key: 'actions',
      width: 150,
      render: (_, row) => (
        <Space size={4}>
          <Button size="small" type="link" icon={<EyeOutlined />} onClick={() => setPreviewRevision(row)}>
            查看
          </Button>
          <Popconfirm
            title={`恢复到 v${row.version_number}？`}
            description="会将该版本内容应用为当前正文，并记录为一个新版本，不会丢失现有内容。"
            okText="确认恢复"
            cancelText="取消"
            onConfirm={() => handleRestoreRevision(row.id)}
          >
            <Button
              size="small"
              type="link"
              icon={<RollbackOutlined />}
              loading={restoringRevisionId === row.id}
            >
              恢复
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  return (
    <Spin spinning={loadingDetail}>
      {contextHolder}

      {!loadingMeta && !hasModels && (
        <Alert
          showIcon
          type="warning"
          style={{ marginBottom: 16 }}
          title="尚未配置可用的 AI 模型"
          description={
            <Space wrap>
              <span>请先前往「模型管理」添加模型地址与 API Key，即可在当前草稿中进行 AI 创作、二创和标题/摘要生成。</span>
              <Link to="/models">
                <Button size="small" type="primary" icon={<RobotOutlined />}>前往模型管理</Button>
              </Link>
            </Space>
          }
        />
      )}

      {/* Top Studio Header Bar */}
      <Card size="small" className="writing-toolbar-card" style={{ marginBottom: 18 }}>
        <div className="writing-toolbar">
          <div className="writing-toolbar-left">
            <Button icon={<ArrowLeftOutlined />} onClick={backToList}>
              草稿列表
            </Button>
            <div className="draft-name-inline">
              <Input
                value={form.draft_name}
                onChange={e => setForm(prev => ({ ...prev, draft_name: e.target.value }))}
                placeholder="草稿名称"
                style={{ width: 220, fontWeight: 600 }}
                maxLength={80}
              />
              {activeArticle && (
                <Space size={4} wrap>
                  <Tag color={activeArticle.version_number > 0 ? 'blue' : 'default'}>
                    {activeArticle.version_number > 0 ? `v${activeArticle.version_number}` : 'v0 构思'}
                  </Tag>
                  <Tag color={statusInfo.color}>{statusInfo.label}</Tag>
                  <Tag color={reviewInfo.color}>{reviewInfo.label}</Tag>
                  {activeArticle.wechat_media_id && (
                    <Tooltip title={`已关联微信草稿：${activeArticle.wechat_media_id}，继续修改后可重新提交覆盖更新`}>
                      <Tag color="cyan" icon={<CheckCircleOutlined />}>已关联微信草稿</Tag>
                    </Tooltip>
                  )}
                </Space>
              )}
            </div>
          </div>

          <Space wrap size={8}>
            <Select<number>
              style={{ minWidth: 205 }}
              loading={loadingMeta}
              placeholder="选择 AI 模型"
              value={selectedModelId}
              onChange={setSelectedModelId}
              options={(meta?.models || []).map(m => ({
                value: m.id,
                label: `${m.name} (${m.model_name})${m.is_default ? ' · 默认' : ''}`,
              }))}
            />
            <Button icon={<SaveOutlined />} loading={saving} onClick={() => saveCurrentArticle()} disabled={isBusyAI}>
              保存
            </Button>
            <Tooltip title="手动保存一个历史版本快照，便于对比或回滚">
              <Button
                icon={<CameraOutlined />}
                disabled={isBusyAI || !hasExistingContent}
                onClick={() => {
                  setSnapshotNote('')
                  setSnapshotModalOpen(true)
                }}
              >
                存快照
              </Button>
            </Tooltip>
            <Button
              icon={<SafetyCertificateOutlined />}
              loading={reviewing}
              disabled={isBusyAI || !hasExistingContent || !hasModels}
              onClick={handleReview}
            >
              AI 审校
            </Button>
            <Button
              type="primary"
              icon={<CloudUploadOutlined />}
              disabled={isBusyAI || saving || renderingHtml || layout.pending || !!layout.error || (!html.trim() && !hasExistingContent)}
              onClick={openSubmitModal}
            >
              提交到草稿箱
            </Button>
          </Space>
        </div>
      </Card>

      {lastWarnings.length > 0 && (
        <Alert
          showIcon
          closable
          type="warning"
          style={{ marginBottom: 16 }}
          onClose={() => setLastWarnings([])}
          title="AI 写作提示"
          description={lastWarnings.join('；')}
        />
      )}

      <div className="writing-layout">
        {/* Left Column: Idea/Creation & Multi-round Iteration */}
        <Card size="small" className="writing-sidebar">
          <Tabs
            size="small"
            activeKey={leftTab}
            onChange={key => setLeftTab(key as 'compose' | 'iterate')}
            items={[
              {
                key: 'compose',
                label: <span><BulbOutlined /> Idea 与创作</span>,
                children: (
                  <div className="editor-fields">
                    <div className="editor-field">
                      <label>核心选题 / 方向<span className="required-star">*</span></label>
                      <Input.TextArea
                        rows={2}
                        value={form.topic}
                        onChange={e => setForm(prev => ({ ...prev, topic: e.target.value }))}
                        placeholder="你想写什么主题？例如：个人开发者如何搭建本地 AI 公众号写作系统"
                      />
                    </div>

                    <div className="editor-field">
                      <label>灵感 / Idea 备忘</label>
                      <Input.TextArea
                        rows={3}
                        value={form.idea_notes}
                        onChange={e => setForm(prev => ({ ...prev, idea_notes: e.target.value }))}
                        placeholder="记录你的原始想法、想解决的痛点、反常识观点或故事线索，随时补充演进…"
                      />
                    </div>

                    <div className="editor-field">
                      <label>标签（逗号分隔）</label>
                      <Input
                        size="small"
                        value={form.tagsText}
                        onChange={e => setForm(prev => ({ ...prev, tagsText: e.target.value }))}
                        placeholder="例如：AI写作, 个人效率, 公众号运营"
                      />
                    </div>

                    <div className="editor-field">
                      <label>参考资料 / 确认事实</label>
                      <Input.TextArea
                        rows={3}
                        value={form.research_notes}
                        onChange={e => setForm(prev => ({ ...prev, research_notes: e.target.value }))}
                        placeholder="粘贴素材、数据、引用或亲身经历，AI 将优先基于这些确认事实进行创作"
                      />
                    </div>

                    <div className="editor-field">
                      <label>目标读者</label>
                      <Input
                        value={form.audience}
                        onChange={e => setForm(prev => ({ ...prev, audience: e.target.value }))}
                        placeholder="例如：独立开发者、产品经理、内容创作者"
                      />
                    </div>

                    <div className="editor-field">
                      <label>写作风格 / 语气</label>
                      <Input
                        value={form.tone}
                        onChange={e => setForm(prev => ({ ...prev, tone: e.target.value }))}
                        placeholder="可自定义或点选预设"
                      />
                      <Space size={4} wrap>
                        {TONE_PRESETS.map(preset => (
                          <Tag
                            key={preset}
                            className="clickable-tag"
                            color={form.tone === preset ? 'green' : undefined}
                            onClick={() => setForm(prev => ({ ...prev, tone: preset }))}
                          >
                            {preset}
                          </Tag>
                        ))}
                      </Space>
                    </div>

                    <div className="editor-field">
                      <label>篇幅目标</label>
                      <Segmented
                        block
                        value={form.target_length}
                        onChange={val => setForm(prev => ({ ...prev, target_length: val as 'short' | 'medium' | 'long' }))}
                        options={[
                          { label: '短篇', value: 'short' },
                          { label: '中篇', value: 'medium' },
                          { label: '长篇', value: 'long' },
                        ]}
                      />
                    </div>

                    <div className="editor-field">
                      <label>额外写作约束</label>
                      <Input.TextArea
                        rows={2}
                        value={form.style_constraints}
                        onChange={e => setForm(prev => ({ ...prev, style_constraints: e.target.value }))}
                        placeholder="例如：每段不超过 3 句、结尾带互动提问、不要空洞鸡汤"
                      />
                    </div>

                    <div className="outline-box">
                      <div className="field-label-row">
                        <span className="outline-box-title">文章提纲（{form.outline.length} 节）</span>
                        <Space size={4}>
                          <Button
                            size="small"
                            type="link"
                            icon={<BulbOutlined />}
                            loading={generatingOutline}
                            disabled={isBusyAI || !hasModels}
                            onClick={handleGenerateOutline}
                          >
                            AI 生成提纲
                          </Button>
                          <Button
                            size="small"
                            type="link"
                            icon={<PlusOutlined />}
                            onClick={() =>
                              setForm(prev => ({
                                ...prev,
                                outline: [...prev.outline, { heading: '', key_points: [] }],
                              }))
                            }
                          >
                            加一节
                          </Button>
                        </Space>
                      </div>
                      {(outlineMeta?.title_options?.length || 0) > 0 && (
                        <div className="title-option-list" style={{ marginBottom: 6 }}>
                          <span className="field-hint">提纲推荐标题（点击采纳）：</span>
                          {outlineMeta!.title_options.map((opt, idx) => (
                            <Button
                              key={idx}
                              size="small"
                              type={form.title === opt ? 'primary' : 'default'}
                              ghost={form.title === opt}
                              onClick={() => setForm(prev => ({ ...prev, title: opt }))}
                              style={{ textAlign: 'left', height: 'auto', whiteSpace: 'normal', paddingBlock: 4 }}
                            >
                              {opt}
                            </Button>
                          ))}
                        </div>
                      )}
                      {form.outline.length === 0 ? (
                        <div className="field-hint">可先「AI 生成提纲」确认结构，也可直接创作全文。</div>
                      ) : (
                        <div className="outline-list">
                          {form.outline.map((sec, idx) => (
                            <div className="outline-item" key={idx}>
                              <div className="image-id-row">
                                <Input
                                  size="small"
                                  value={sec.heading}
                                  placeholder={`第 ${idx + 1} 节小标题`}
                                  onChange={e => updateOutlineSection(idx, { heading: e.target.value })}
                                />
                                <Button
                                  size="small"
                                  type="text"
                                  danger
                                  icon={<DeleteOutlined />}
                                  onClick={() =>
                                    setForm(prev => ({
                                      ...prev,
                                      outline: prev.outline.filter((_, i) => i !== idx),
                                    }))
                                  }
                                />
                              </div>
                              <Input.TextArea
                                rows={2}
                                size="small"
                                value={(sec.key_points || []).join('\n')}
                                placeholder="本节要点（每行一条）"
                                onChange={e =>
                                  updateOutlineSection(idx, {
                                    key_points: e.target.value.split('\n').filter(Boolean),
                                  })
                                }
                              />
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {!hasExistingContent ? (
                      <Button
                        block
                        type="primary"
                        size="large"
                        icon={<ThunderboltOutlined />}
                        loading={generatingArticle}
                        disabled={isBusyAI || !hasModels}
                        onClick={() => runGenerateArticle(false)}
                      >
                        AI 创作初稿（生成 v1）
                      </Button>
                    ) : (
                      <div className="two-button-row">
                        <Button
                          block
                          icon={<RedoOutlined />}
                          loading={generatingArticle}
                          disabled={isBusyAI || !hasModels}
                          onClick={() => setRegenModalOpen(true)}
                        >
                          重新创作 (v{nextVersionNum})
                        </Button>
                        <Button
                          block
                          type="primary"
                          icon={<EditOutlined />}
                          onClick={() => setLeftTab('iterate')}
                        >
                          去二创/优化
                        </Button>
                      </div>
                    )}
                  </div>
                ),
              },
              {
                key: 'iterate',
                label: (
                  <Space size={6}>
                    <BranchesOutlined />
                    <span>二创 / 迭代</span>
                    {hasExistingContent && (
                      <Badge count={`第${nextIterationNum}创`} color="#00845f" size="small" />
                    )}
                  </Space>
                ),
                children: (
                  <div className="editor-fields">
                    {!hasExistingContent ? (
                      <Empty
                        image={Empty.PRESENTED_IMAGE_SIMPLE}
                        description="请先在「Idea 与创作」生成初稿，或直接在右侧编写正文后再进行二创/三创优化"
                      >
                        <Button type="primary" onClick={() => setLeftTab('compose')}>去创作初稿</Button>
                      </Empty>
                    ) : (
                      <>
                        <Alert
                          showIcon
                          type="info"
                          title={`当前版本 v${activeArticle?.version_number || 1} · 即将进行第 ${nextIterationNum} 轮优化`}
                          description="可随时在顶部切换不同 AI 模型做多轮接力润色；每次优化都会自动保存历史版本，支持一键回滚。"
                        />

                        <div className="editor-field">
                          <label>优化模式</label>
                          <Select
                            value={rewriteMode}
                            onChange={setRewriteMode}
                            options={REWRITE_MODES}
                          />
                        </div>

                        <div className="editor-field">
                          <label>快捷优化方向（点击填入）</label>
                          <Space size={6} wrap>
                            {REWRITE_PRESETS.map(preset => (
                              <Tag
                                key={preset}
                                className="clickable-tag"
                                onClick={() => setRewriteInstruction(preset)}
                              >
                                {preset.slice(0, 15)}…
                              </Tag>
                            ))}
                          </Space>
                        </div>

                        {(reviewIssues.length > 0 || publishBlockers.length > 0) && (
                          <Button
                            size="small"
                            icon={<SafetyCertificateOutlined />}
                            onClick={importReviewToRewrite}
                          >
                            一键导入 AI 审校问题（{reviewIssues.length + publishBlockers.length} 条）
                          </Button>
                        )}

                        <div className="editor-field">
                          <label>本轮二创 / 修改指令<span className="required-star">*</span></label>
                          <Input.TextArea
                            rows={5}
                            value={rewriteInstruction}
                            onChange={e => setRewriteInstruction(e.target.value)}
                            placeholder="告诉 AI 这轮想怎么改，例如：&#10;1. 开头换成更贴近职场开发者的真实痛点故事&#10;2. 第二节补充 3 个具体实操步骤&#10;3. 结尾增加一句引导评论区讨论的问题"
                          />
                        </div>

                        <Button
                          block
                          type="primary"
                          size="large"
                          icon={<SendOutlined />}
                          loading={rewriting}
                          disabled={isBusyAI || !rewriteInstruction.trim() || !hasModels}
                          onClick={handleRewrite}
                        >
                          执行第 {nextIterationNum} 轮 AI 优化（生成 v{nextVersionNum}）
                        </Button>

                        <Divider style={{ margin: '6px 0' }} />

                        <Button
                          block
                          icon={<RedoOutlined />}
                          loading={generatingArticle}
                          disabled={isBusyAI || !hasModels}
                          onClick={() => setRegenModalOpen(true)}
                        >
                          推倒重来：按当前 Idea 重新创作整篇
                        </Button>
                      </>
                    )}
                  </div>
                ),
              },
            ]}
          />
        </Card>

        {/* Right Column: Title/Digest AI Generators, Editor, Phone Preview, Revisions & Audit */}
        <Card size="small" className="writing-main">
          <Spin spinning={generatingArticle || rewriting} tip={rewriting ? `AI 正在执行第 ${nextIterationNum} 轮迭代优化…` : 'AI 正在创作公众号文章…'}>
            <div className="editor-fields">
              <div className="editor-field">
                <div className="field-label-row">
                  <label>公众号正式标题（title）<span className="required-star">*</span></label>
                  <Button
                    size="small"
                    type="link"
                    icon={<ThunderboltOutlined />}
                    disabled={isBusyAI || !hasModels}
                    onClick={() => setTitleModalOpen(true)}
                  >
                    AI 生成候选标题
                  </Button>
                </div>
                <Input
                  size="large"
                  value={form.title}
                  onChange={e => setForm(prev => ({ ...prev, title: e.target.value }))}
                  placeholder="可手动输入，或点击右上角「AI 生成候选标题」批量挑选（微信建议 ≤ 32 字）"
                  showCount
                  maxLength={64}
                  status={form.title.length > 32 ? 'warning' : undefined}
                />
                {form.title.length > 32 && (
                  <div className="field-hint field-hint-warn">
                    当前标题 {form.title.length} 字，超过 32 字可能触发微信 45003 错误
                  </div>
                )}
              </div>

              <div className="three-columns">
                <div className="editor-field">
                  <label>作者</label>
                  <Input
                    value={form.author}
                    onChange={e => setForm(prev => ({ ...prev, author: e.target.value }))}
                    placeholder="选填，公众号署名"
                    maxLength={32}
                  />
                </div>
                <div className="editor-field">
                  <label>副标题 / 导语</label>
                  <Input
                    value={form.subtitle}
                    onChange={e => setForm(prev => ({ ...prev, subtitle: e.target.value }))}
                    placeholder="展示在正文顶部引言区"
                  />
                </div>
                <div className="editor-field">
                  <label>微信排版主题</label>
                  <Select
                    value={form.theme}
                    loading={renderingHtml}
                    onChange={theme => handleRerenderHtml(theme)}
                    options={(meta?.themes || []).map(t => ({
                      value: t.id,
                      label: (
                        <Space size={6}>
                          <span className="theme-dot" style={{ background: t.accent }} />
                          <span>{t.name}</span>
                        </Space>
                      ),
                    }))}
                  />
                </div>
              </div>

              <div className="editor-field">
                <div className="field-label-row">
                  <label>摘要（digest）</label>
                  <Button
                    size="small"
                    type="link"
                    icon={<ThunderboltOutlined />}
                    disabled={isBusyAI || !hasModels}
                    onClick={() => setDigestModalOpen(true)}
                  >
                    AI 生成摘要与导语
                  </Button>
                </div>
                <Input.TextArea
                  rows={2}
                  value={form.digest}
                  onChange={e => setForm(prev => ({ ...prev, digest: e.target.value }))}
                  placeholder="可手动填写，或点击「AI 生成摘要与导语」自动提炼（≤ 120 字）"
                  showCount
                  maxLength={120}
                />
              </div>

              <div className="editor-field">
                <div className="field-label-row">
                  <label><PictureOutlined /> 封面 AI 配图提示词（用于微信公众号 AI 配图）</label>
                  <Space size={4}>
                    {form.cover_prompt.trim() && (
                      <Button
                        size="small"
                        type="link"
                        icon={<CopyOutlined />}
                        onClick={() => copyText(form.cover_prompt, '已复制封面提示词，可直接粘贴到公众号 AI 配图')}
                      >
                        一键复制
                      </Button>
                    )}
                    <Button
                      size="small"
                      type="link"
                      icon={<PictureOutlined />}
                      disabled={isBusyAI || !hasModels}
                      onClick={() => setCoverModalOpen(true)}
                    >
                      AI 生成封面提示词{coverCandidates.length > 0 ? ` (${coverCandidates.length} 套)` : ''}
                    </Button>
                  </Space>
                </div>
                <Input.TextArea
                  rows={2}
                  value={form.cover_prompt}
                  onChange={e => setForm(prev => ({ ...prev, cover_prompt: e.target.value }))}
                  placeholder="点击右上角「AI 生成封面提示词」，生成适配微信 2.35:1 头条与 1:1 转发裁切的中文/英文 AI 配图提示词"
                />
              </div>

              {layout.error ? (
                <Alert showIcon type="error" title="图表未生成，暂时无法提交" description={layout.error} />
              ) : layout.pending ? (
                <Space size={8}><Spin size="small" /><span className="field-hint">正在本地生成排版预览…</span></Space>
              ) : diagramCount > 0 && (
                <Space wrap size={6}>
                  <Tag color="success" icon={<PictureOutlined />}>{diagramCount} 张 PNG 已就绪</Tag>
                  <span className="field-hint">编辑 Markdown 会更新排版，确认提交后上传图片。</span>
                  {rightTab !== 'preview' && (
                    <Button type="link" size="small" onClick={() => setRightTab('preview')}>查看图表</Button>
                  )}
                </Space>
              )}
              <Tabs
                activeKey={rightTab}
                onChange={key => setRightTab(key as typeof rightTab)}
                items={[
                  {
                    key: 'markdown',
                    label: <span><EditOutlined /> Markdown 正文</span>,
                    children: (
                      <div className="editor-fields">
                        <div className="field-label-row">
                          <span className="field-hint">
                            正文约 {markdownCharCount} 字（支持标题、加粗、引用、列表、代码块和 Mermaid 图表）
                          </span>
                          <Space size={8}>
                            <Button
                              size="small"
                              icon={<SyncOutlined />}
                              loading={renderingHtml}
                              onClick={() => handleRerenderHtml()}
                            >
                              同步排版 HTML
                            </Button>
                          </Space>
                        </div>
                        <Input.TextArea
                          rows={18}
                          className="writing-markdown-area"
                          value={form.content_markdown}
                          onChange={e => {
                            const markdown = e.target.value
                            setForm(prev => ({
                              ...prev,
                              content_markdown: markdown,
                              autoLayout: prev.autoLayout || hasMermaid(markdown) || hasMermaid(prev.content_markdown)
                                || prev.content_html.includes('data-mermaid='),
                            }))
                          }}
                          placeholder="在左侧完善 Idea 并点击「AI 创作初稿」，或直接在此编写/微调 Markdown 正文…"
                        />
                      </div>
                    ),
                  },
                  {
                    key: 'preview',
                    label: <span><MobileOutlined /> 手机排版预览</span>,
                    children: (
                      <div className="phone-preview-wrap">
                        <div className="phone-theme-strip">
                          <Space wrap size={6}>
                            <span className="field-hint">切换排版主题：</span>
                            {(meta?.themes || []).map(t => (
                              <Button
                                key={t.id}
                                size="small"
                                type={form.theme === t.id ? 'primary' : 'default'}
                                ghost={form.theme === t.id}
                                loading={renderingHtml && form.theme === t.id}
                                onClick={() => handleRerenderHtml(t.id)}
                              >
                                <span className="theme-dot" style={{ background: t.accent }} />
                                {t.name}
                              </Button>
                            ))}
                          </Space>
                        </div>
                        <div className="phone-mockup">
                          <div className="phone-notch">微信公众号文章效果预览</div>
                          <iframe
                            title="微信公众号手机排版预览"
                            className="phone-iframe"
                            sandbox=""
                            srcDoc={buildPhonePreviewDoc(form.title, form.author, layout.preview)}
                          />
                        </div>
                      </div>
                    ),
                  },
                  {
                    key: 'html',
                    label: <span><EyeOutlined /> 微信 HTML</span>,
                    children: (
                      <div className="editor-fields">
                        <div className="field-label-row">
                          <span className="field-hint">
                            微信 HTML（{html.length} 字符 · {(htmlByteSize / 1024).toFixed(1)} KB）
                            {html.includes('data-mermaid=') && ' 请保留 data-mermaid 标记，提交时将替换为微信图片地址。'}
                          </span>
                          <Button size="small" icon={<SyncOutlined />} loading={renderingHtml} onClick={() => handleRerenderHtml()}>
                            从 Markdown 覆盖生成
                          </Button>
                        </div>
                        <Input.TextArea
                          rows={18}
                          className="code-textarea"
                          value={html}
                          readOnly={!!form.autoLayout && layout.pending}
                          onChange={e => setForm(prev => ({ ...prev, content_html: e.target.value, autoLayout: false }))}
                          placeholder="这里将显示用于提交微信草稿箱的内联样式 HTML"
                        />
                      </div>
                    ),
                  },
                  {
                    key: 'review',
                    label: (
                      <Space size={6}>
                        <SafetyCertificateOutlined />
                        <span>核实与审校</span>
                        {(openQuestions.length + reviewIssues.length) > 0 && (
                          <Badge count={openQuestions.length + reviewIssues.length} size="small" color="#fa8c16" />
                        )}
                      </Space>
                    ),
                    children: (
                      <div className="editor-fields">
                        <div className="field-label-row">
                          <Space>
                            <Tag color={reviewInfo.color}>{reviewInfo.label}</Tag>
                            {reviewData.human_approved && (
                              <span className="field-hint">
                                已由 {reviewData.human_approved_by} 于 {formatDateTime(reviewData.human_approved_at || '')} 确认通过
                              </span>
                            )}
                          </Space>
                          <Space wrap>
                            {(reviewIssues.length > 0 || publishBlockers.length > 0) && (
                              <Button size="small" type="primary" ghost icon={<BranchesOutlined />} onClick={importReviewToRewrite}>
                                带入审校意见去二创
                              </Button>
                            )}
                            <Button
                              size="small"
                              icon={<SafetyCertificateOutlined />}
                              loading={reviewing}
                              disabled={isBusyAI || !hasExistingContent || !hasModels}
                              onClick={handleReview}
                            >
                              运行 AI 审校
                            </Button>
                            {activeArticle && (
                              <Button
                                size="small"
                                type={activeArticle.review_status === 'approved' ? 'default' : 'primary'}
                                ghost={activeArticle.review_status !== 'approved'}
                                onClick={() => handleHumanApprove(activeArticle.review_status !== 'approved')}
                              >
                                {activeArticle.review_status === 'approved' ? '取消通过标记' : '人工标记通过'}
                              </Button>
                            )}
                          </Space>
                        </div>

                        {openQuestions.length > 0 && (
                          <Alert
                            showIcon
                            type="warning"
                            title={`待核实问题（${openQuestions.length} 条）`}
                            description={
                              <ul className="compact-list">
                                {openQuestions.map((q, idx) => <li key={idx}>{q}</li>)}
                              </ul>
                            }
                          />
                        )}

                        {sources.length > 0 && (
                          <Alert
                            showIcon
                            type="info"
                            title="参考来源"
                            description={
                              <ul className="compact-list">
                                {sources.map((s, idx) => <li key={idx}>{s}</li>)}
                              </ul>
                            }
                          />
                        )}

                        {publishBlockers.length > 0 && (
                          <Alert
                            showIcon
                            type="error"
                            title="高风险阻塞项（建议修改后再提交）"
                            description={
                              <ul className="compact-list">
                                {publishBlockers.map((b, idx) => <li key={idx}>{b}</li>)}
                              </ul>
                            }
                          />
                        )}

                        {reviewData.summary && (
                          <Alert
                            showIcon
                            type={reviewData.approved ? 'success' : 'info'}
                            title="AI 审校总结"
                            description={reviewData.summary}
                          />
                        )}

                        {reviewIssues.length > 0 ? (
                          <div className="review-issue-list">
                            {reviewIssues.map((issue, idx) => (
                              <div className="review-issue-card" key={idx}>
                                <div className="draft-title-line">
                                  <Tag color={SEVERITY_COLOR[issue.severity] || 'default'}>{issue.severity}</Tag>
                                  <Tag>{issue.category}</Tag>
                                  <span className="field-hint">位置：{issue.location}</span>
                                  {issue.needs_human_decision && <Tag color="orange">需人工确认</Tag>}
                                </div>
                                <div className="review-issue-msg">{issue.message}</div>
                                {issue.suggestion && (
                                  <div className="review-issue-suggestion">建议：{issue.suggestion}</div>
                                )}
                              </div>
                            ))}
                          </div>
                        ) : (
                          !reviewData.summary && (
                            <Empty
                              image={Empty.PRESENTED_IMAGE_SIMPLE}
                              description="尚未执行 AI 审校，可点击上方「运行 AI 审校」检查事实、逻辑与微信格式"
                            />
                          )
                        )}
                      </div>
                    ),
                  },
                  {
                    key: 'revisions',
                    label: (
                      <Space size={6}>
                        <BranchesOutlined />
                        <span>版本历史</span>
                        {revisions.length > 0 && <Badge count={revisions.length} size="small" color="#00845f" />}
                      </Space>
                    ),
                    children: (
                      <Table<WritingRevision>
                        size="small"
                        rowKey="id"
                        columns={revisionColumns}
                        dataSource={revisions}
                        pagination={{ pageSize: 8, hideOnSinglePage: true }}
                        locale={{
                          emptyText: (
                            <Empty
                              image={Empty.PRESENTED_IMAGE_SIMPLE}
                              description="每次初创、重新创作、二创/三创或手动存快照都会自动记录在这里，支持随时预览和回滚"
                            />
                          ),
                        }}
                      />
                    ),
                  },
                  {
                    key: 'tasks',
                    label: (
                      <Space size={6}>
                        <HistoryOutlined />
                        <span>任务记录</span>
                        {tasks.length > 0 && <Badge count={tasks.length} size="small" color="#627376" />}
                      </Space>
                    ),
                    children: (
                      <Table<WritingTask>
                        size="small"
                        rowKey="id"
                        columns={taskColumns}
                        dataSource={tasks}
                        pagination={{ pageSize: 8, hideOnSinglePage: true }}
                        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无 AI 任务记录" /> }}
                      />
                    ),
                  },
                ]}
              />
            </div>
          </Spin>
        </Card>
      </div>

      {/* Regenerate Confirmation Modal */}
      <Modal
        title={`重新创作整篇文章（生成 v${nextVersionNum}）`}
        open={regenModalOpen}
        width={540}
        okText="开始重新创作"
        cancelText="取消"
        confirmLoading={generatingArticle}
        onCancel={() => setRegenModalOpen(false)}
        onOk={() => runGenerateArticle(true, regenHint)}
      >
        <div className="editor-fields">
          <Alert
            showIcon
            type="info"
            title="当前版本不会丢失"
            description={`系统会保留现有版本（v${activeArticle?.version_number || 1}）在「版本历史」中，并按左侧最新的选题、Idea、素材与提纲重新创作一篇全新的 v${nextVersionNum}。`}
          />
          <div className="editor-field">
            <label>本次重新创作的新方向 / 调整要求（选填）</label>
            <Input.TextArea
              rows={3}
              value={regenHint}
              onChange={e => setRegenHint(e.target.value)}
              placeholder="例如：换一个更有反差感的切入角度、更偏技术实操干货、或者更适合周末轻松阅读的随笔风格…"
            />
          </div>
        </div>
      </Modal>

      {/* AI Title Generator Modal */}
      <Modal
        title="AI 生成公众号候选标题"
        open={titleModalOpen}
        width={620}
        onCancel={() => setTitleModalOpen(false)}
        footer={
          <Space>
            <Button onClick={() => setTitleModalOpen(false)}>关闭</Button>
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={generatingTitle}
              disabled={!hasModels}
              onClick={handleGenerateTitles}
            >
              {titleCandidates.length > 0 ? '换一批候选标题' : '生成 5 个候选标题'}
            </Button>
          </Space>
        }
      >
        <div className="editor-fields">
          <div className="editor-field">
            <label>额外要求（选填）</label>
            <Input
              value={titleRequirement}
              onChange={e => setTitleRequirement(e.target.value)}
              placeholder="例如：风格克制专业、带数字清单、疑问句式、突出效率提升"
              onPressEnter={handleGenerateTitles}
            />
          </div>

          <Spin spinning={generatingTitle} tip="AI 正在构思不同角度的候选标题…">
            {titleCandidates.length === 0 ? (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="点击下方「生成 5 个候选标题」，AI 将结合你的选题、Idea 和正文生成多角度备选标题"
              />
            ) : (
              <div className="candidate-list">
                {titleCandidates.map((item, idx) => (
                  <div className="candidate-card" key={idx}>
                    <div className="candidate-head">
                      <Space size={6} wrap>
                        <Tag color="green">{item.angle}</Tag>
                        <Tag color={item.length <= 32 ? 'default' : 'warning'}>{item.length} 字</Tag>
                      </Space>
                      <Button
                        size="small"
                        type={form.title === item.title ? 'default' : 'primary'}
                        onClick={() => {
                          setForm(prev => ({ ...prev, title: item.title }))
                          setTitleModalOpen(false)
                          messageApi.success('已采用该标题（记得保存）')
                        }}
                      >
                        {form.title === item.title ? '当前标题' : '采用此标题'}
                      </Button>
                    </div>
                    <div className="candidate-title">{item.title}</div>
                    {item.reason && <div className="field-hint">{item.reason}</div>}
                  </div>
                ))}
              </div>
            )}
          </Spin>
        </div>
      </Modal>

      {/* AI Digest Generator Modal */}
      <Modal
        title="AI 生成公众号摘要与导语"
        open={digestModalOpen}
        width={620}
        onCancel={() => setDigestModalOpen(false)}
        footer={
          <Space>
            <Button onClick={() => setDigestModalOpen(false)}>关闭</Button>
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={generatingDigest}
              disabled={!hasModels}
              onClick={handleGenerateDigests}
            >
              {digestCandidates.length > 0 ? '换一批摘要' : '生成 3 条推荐摘要'}
            </Button>
          </Space>
        }
      >
        <div className="editor-fields">
          <div className="editor-field">
            <label>额外要求（选填）</label>
            <Input
              value={digestRequirement}
              onChange={e => setDigestRequirement(e.target.value)}
              placeholder="例如：控制在 70 字以内、突出核心结论、适合转发朋友圈展示"
              onPressEnter={handleGenerateDigests}
            />
          </div>

          <Spin spinning={generatingDigest} tip="AI 正在提炼文章核心摘要与导语…">
            {digestCandidates.length === 0 ? (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="点击下方「生成 3 条推荐摘要」，AI 将结合标题与正文提炼不同风格的微信摘要"
              />
            ) : (
              <div className="candidate-list">
                {digestCandidates.map((item, idx) => (
                  <div className="candidate-card" key={idx}>
                    <div className="candidate-head">
                      <Space size={6}>
                        <Tag color="blue">{item.style}</Tag>
                        <Tag color={item.length <= 120 ? 'default' : 'warning'}>{item.length} 字</Tag>
                      </Space>
                      <Space size={6}>
                        <Button
                          size="small"
                          onClick={() => {
                            setForm(prev => ({ ...prev, digest: item.digest }))
                            setDigestModalOpen(false)
                            messageApi.success('已填入摘要')
                          }}
                        >
                          仅用摘要
                        </Button>
                        {item.subtitle && (
                          <Button
                            size="small"
                            type="primary"
                            onClick={() => {
                              setForm(prev => ({ ...prev, digest: item.digest, subtitle: item.subtitle }))
                              setDigestModalOpen(false)
                              messageApi.success('已填入摘要与导语')
                            }}
                          >
                            摘要+导语一起采用
                          </Button>
                        )}
                      </Space>
                    </div>
                    <div className="candidate-body">{item.digest}</div>
                    {item.subtitle && <div className="field-hint">配套导语：{item.subtitle}</div>}
                  </div>
                ))}
              </div>
            )}
          </Spin>
        </div>
      </Modal>

      {/* AI Cover Prompt Generator Modal */}
      <Modal
        title="AI 生成微信公众号封面配图提示词"
        open={coverModalOpen}
        width={760}
        onCancel={() => setCoverModalOpen(false)}
        footer={
          <Space>
            <Button onClick={() => setCoverModalOpen(false)}>关闭</Button>
            <Button
              type="primary"
              icon={<PictureOutlined />}
              loading={generatingCover}
              disabled={!hasModels}
              onClick={handleGenerateCoverPrompts}
            >
              {coverCandidates.length > 0 ? '换一批封面方案' : '生成 3 套封面提示词'}
            </Button>
          </Space>
        }
      >
        <div className="editor-fields">
          <Alert
            showIcon
            type="info"
            title="专为微信公众号封面优化"
            description="自动规避画面乱码文字与水印，优先采用居中构图以兼容微信头条 2.35:1 横图与转发 1:1 方形裁切；中文提示词可直接粘贴到公众号后台「AI 配图」。"
          />

          <div className="two-columns">
            <div className="editor-field">
              <label>封面比例</label>
              <Select<'2.35:1' | '1:1' | '16:9'>
                value={coverAspectRatio}
                onChange={setCoverAspectRatio}
                options={[
                  { value: '2.35:1', label: '2.35:1 · 微信头条横图（推荐）' },
                  { value: '1:1', label: '1:1 · 次条 / 朋友圈分享方图' },
                  { value: '16:9', label: '16:9 · 通用宽屏封面' },
                ]}
              />
            </div>
            <div className="editor-field">
              <label>偏好画风（选填，留空则生成多种风格）</label>
              <Input
                value={coverVisualStyle}
                onChange={e => setCoverVisualStyle(e.target.value)}
                placeholder="例如：极简3D质感 / 胶片摄影"
              />
            </div>
          </div>

          <Space size={4} wrap>
            <span className="field-hint">常用画风：</span>
            {COVER_STYLE_PRESETS.map(style => (
              <Tag
                key={style}
                className="clickable-tag"
                color={coverVisualStyle === style ? 'green' : undefined}
                onClick={() => setCoverVisualStyle(prev => (prev === style ? '' : style))}
              >
                {style}
              </Tag>
            ))}
          </Space>

          <div className="editor-field">
            <label>画面补充要求（选填）</label>
            <Input
              value={coverRequirement}
              onChange={e => setCoverRequirement(e.target.value)}
              placeholder="例如：主色调偏翡翠绿、包含笔记本电脑与光束意象、不要出现人物正脸"
              onPressEnter={handleGenerateCoverPrompts}
            />
          </div>

          <Spin spinning={generatingCover} tip="AI 正在设计微信公众号封面视觉方案与配图提示词…">
            {coverCandidates.length === 0 ? (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="点击下方「生成 3 套封面提示词」，获取适配微信公众号 AI 配图与 Midjourney/Flux 的中英文提示词"
              />
            ) : (
              <div className="candidate-list">
                {coverCandidates.map((item, idx) => {
                  const adopted = form.cover_prompt.trim() === item.prompt_zh.trim()
                  return (
                    <div className="candidate-card" key={idx}>
                      <div className="candidate-head">
                        <Space size={6} wrap>
                          <Tag color="green">{item.style}</Tag>
                          <Tag color="blue">{item.aspect_ratio}</Tag>
                          {item.color_palette && <Tag>{item.color_palette}</Tag>}
                        </Space>
                        <Space size={6} wrap>
                          <Button
                            size="small"
                            icon={<CopyOutlined />}
                            onClick={() => copyText(item.prompt_zh, '已复制中文提示词（可直接粘贴至公众号 AI 配图）')}
                          >
                            复制中文
                          </Button>
                          {item.prompt_en && (
                            <Button
                              size="small"
                              icon={<CopyOutlined />}
                              onClick={() => copyText(item.prompt_en, '已复制英文提示词')}
                            >
                              复制英文
                            </Button>
                          )}
                          <Button
                            size="small"
                            type={adopted ? 'default' : 'primary'}
                            onClick={() => applyCoverPrompt(item.prompt_zh || item.prompt_en)}
                          >
                            {adopted ? '已采用' : '采用此方案'}
                          </Button>
                        </Space>
                      </div>

                      {item.concept && <div className="cover-concept">创意构思：{item.concept}</div>}

                      <div className="cover-prompt-block">
                        <div className="cover-prompt-label">微信公众号 AI 配图提示词（中文）</div>
                        <div className="candidate-body">{item.prompt_zh}</div>
                      </div>

                      {item.prompt_en && (
                        <div className="cover-prompt-block">
                          <div className="cover-prompt-label">英文生图提示词（Midjourney / Flux）</div>
                          <div className="cover-prompt-en">{item.prompt_en}</div>
                        </div>
                      )}

                      <div className="field-hint">
                        {item.negative_prompt && <div>避坑 / 负向词：{item.negative_prompt}</div>}
                        {item.composition_tip && <div>裁剪与构图建议：{item.composition_tip}</div>}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </Spin>
        </div>
      </Modal>

      {/* Manual Snapshot Modal */}
      <Modal
        title={`保存版本快照（生成 v${nextVersionNum}）`}
        open={snapshotModalOpen}
        okText="保存快照"
        cancelText="取消"
        confirmLoading={saving}
        onCancel={() => setSnapshotModalOpen(false)}
        onOk={handleSaveSnapshotConfirm}
      >
        <div className="editor-field">
          <label>版本备注（选填）</label>
          <Input
            value={snapshotNote}
            onChange={e => setSnapshotNote(e.target.value)}
            placeholder="例如：手工润色完第二部分案例，准备提交前备份"
            onPressEnter={handleSaveSnapshotConfirm}
          />
        </div>
      </Modal>

      {/* Revision Preview Modal */}
      <Modal
        title={previewRevision ? `历史版本预览 · v${previewRevision.version_number}` : '版本预览'}
        open={Boolean(previewRevision)}
        width={760}
        onCancel={() => setPreviewRevision(null)}
        footer={
          previewRevision ? (
            <Space>
              <Button onClick={() => setPreviewRevision(null)}>关闭</Button>
              <Popconfirm
                title={`确定恢复到 v${previewRevision.version_number}？`}
                description="恢复后会生成新版本，当前内容仍可在版本历史中找回。"
                okText="确认恢复"
                cancelText="取消"
                onConfirm={() => handleRestoreRevision(previewRevision.id)}
              >
                <Button
                  type="primary"
                  icon={<RollbackOutlined />}
                  loading={restoringRevisionId === previewRevision.id}
                >
                  恢复此版本为当前编辑稿
                </Button>
              </Popconfirm>
            </Space>
          ) : null
        }
      >
        {previewRevision && (
          <div className="editor-fields">
            <Space wrap>
              <Tag color={(REVISION_ACTION_META[previewRevision.action_type] || { color: 'default' }).color}>
                {(REVISION_ACTION_META[previewRevision.action_type] || { label: previewRevision.action_type }).label}
              </Tag>
              {previewRevision.model_display_name && <Tag>{previewRevision.model_display_name}</Tag>}
              <span className="field-hint">{formatDateTime(previewRevision.created_at)}</span>
            </Space>
            {previewRevision.note && <Alert type="info" showIcon title={previewRevision.note} />}
            <div><strong>标题：</strong>{previewRevision.title || '无标题'}</div>
            {previewRevision.digest && <div><strong>摘要：</strong>{previewRevision.digest}</div>}
            {revisionLayout.pending && <Spin size="small" />}
            {revisionLayout.error && <Alert type="error" showIcon title={revisionLayout.error} />}
            <iframe
              title="历史版本预览"
              className="preview-frame preview-frame-tall"
              sandbox=""
              srcDoc={buildPhonePreviewDoc(previewRevision.title, form.author, revisionLayout.preview)}
            />
          </div>
        )}
      </Modal>

      {/* Submit to WeChat Drafts Modal */}
      <Modal
        title="提交到微信公众号草稿箱"
        open={submitModalOpen}
        width={640}
        onCancel={() => { if (!submitting) setSubmitModalOpen(false) }}
        footer={
          submitResult ? (
            <Space>
              <Button onClick={() => setSubmitModalOpen(false)}>关闭</Button>
              <Link to="/drafts">
                <Button type="primary" icon={<FileTextOutlined />}>前往草稿箱查看</Button>
              </Link>
            </Space>
          ) : (
            <Space>
              <Button disabled={submitting} onClick={() => setSubmitModalOpen(false)}>取消</Button>
              <Button
                type="primary"
                icon={<CloudUploadOutlined />}
                loading={submitting}
                disabled={!submitConfirmed || !form.thumb_media_id.trim()}
                onClick={handleSubmitToWechatDraft}
              >
                {submitMode === 'update' ? '确认更新微信草稿' : '确认提交为新草稿'}
              </Button>
            </Space>
          )
        }
      >
        <div className="editor-fields">
          {submitResult ? (
            <Alert
              showIcon
              type="success"
              title="提交成功"
              description={
                <Space direction="vertical" size={6}>
                  <span>{submitResult.message}</span>
                  <Space>
                    <span>草稿 media_id：<code>{submitResult.media_id}</code></span>
                    <Button size="small" icon={<CopyOutlined />} onClick={() => copyMediaId(submitResult.media_id)}>
                      复制
                    </Button>
                  </Space>
                </Space>
              }
            />
          ) : (
            <>
              {!meta?.has_wechat_credentials && (
                <Alert
                  showIcon
                  type="error"
                  title="尚未配置微信公众号凭证"
                  description="请在项目根目录 .env 中填写 WECHAT_APPID 和 WECHAT_APPSECRET 后重试提交。"
                />
              )}

              <div className="submit-checklist">
                <div className="outline-box-title">提交前检查</div>
                <Space wrap size={6}>
                  <Tag color={form.title.trim() && form.title.length <= 32 ? 'success' : 'warning'} icon={form.title.length <= 32 ? <CheckCircleOutlined /> : <ExclamationCircleOutlined />}>
                    标题 {form.title.length} / 32 字
                  </Tag>
                  <Tag color={htmlByteSize > 0 && htmlByteSize < 1024 * 1024 ? 'success' : 'error'}>
                    HTML {(htmlByteSize / 1024).toFixed(1)} KB
                  </Tag>
                  <Tag color={openQuestions.length === 0 ? 'success' : 'warning'}>
                    待核实项 {openQuestions.length} 条
                  </Tag>
                  <Tag color={reviewInfo.color}>审校状态：{reviewInfo.label}</Tag>
                </Space>
                {Object.keys(submitImages).length > 0 && (
                  <div className="mermaid-confirm">
                    <div className="field-hint">确认后将上传以下 {Object.keys(submitImages).length} 张 PNG，重复图表只上传一次。</div>
                    <div className="mermaid-thumbnails">
                      {Object.entries(submitImages).map(([id, png], index) => (
                        <img key={id} alt={`Mermaid 图表 ${index + 1}`} src={`data:image/png;base64,${png}`} />
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {activeArticle?.wechat_media_id && (
                <div className="editor-field">
                  <label>提交方式</label>
                  <Radio.Group value={submitMode} onChange={e => setSubmitMode(e.target.value)}>
                    <Radio value="update">更新已关联草稿（<code>{activeArticle.wechat_media_id.slice(0, 14)}…</code>）</Radio>
                    <Radio value="add">另存为新的微信草稿</Radio>
                  </Radio.Group>
                </div>
              )}

              <div className="editor-field">
                <label>封面永久素材 ID（thumb_media_id）<span className="required-star">*</span></label>
                <Input
                  value={form.thumb_media_id}
                  onChange={e => setForm(prev => ({ ...prev, thumb_media_id: e.target.value }))}
                  placeholder="必填，微信公众平台永久图片素材 MediaID"
                />
                {(meta?.reusable_thumbs?.length || 0) > 0 && (
                  <Select
                    allowClear
                    size="small"
                    placeholder="快捷操作：从本地已同步草稿中复用封面素材 ID"
                    value={undefined}
                    onChange={val => {
                      if (val) setForm(prev => ({ ...prev, thumb_media_id: String(val) }))
                    }}
                    options={meta!.reusable_thumbs.map(t => ({
                      value: t.thumb_media_id,
                      label: `${t.title.slice(0, 24)} (${t.thumb_media_id.slice(0, 16)}…)`,
                    }))}
                  />
                )}
                {form.cover_prompt.trim() ? (
                  <div className="submit-cover-prompt-tip">
                    <div className="field-label-row">
                      <span className="field-hint"><PictureOutlined /> 本文封面 AI 配图提示词：</span>
                      <Button
                        size="small"
                        type="link"
                        icon={<CopyOutlined />}
                        onClick={() => copyText(form.cover_prompt, '已复制封面提示词，可在公众号后台 AI 配图使用')}
                      >
                        复制去公众号配图
                      </Button>
                    </div>
                    <div className="field-hint">{form.cover_prompt}</div>
                  </div>
                ) : (
                  <div className="field-hint">
                    还没有封面图？可先关闭弹窗或点击
                    <Button
                      size="small"
                      type="link"
                      style={{ paddingInline: 4 }}
                      onClick={() => {
                        setSubmitModalOpen(false)
                        setCoverModalOpen(true)
                      }}
                    >
                      AI 生成封面提示词
                    </Button>
                    用于公众号后台 AI 配图。
                  </div>
                )}
              </div>

              <div className="two-columns">
                <div className="editor-field">
                  <label>草稿标题<span className="required-star">*</span></label>
                  <Input
                    value={form.title}
                    onChange={e => setForm(prev => ({ ...prev, title: e.target.value }))}
                    maxLength={64}
                  />
                </div>
                <div className="editor-field">
                  <label>作者</label>
                  <Input
                    value={form.author}
                    onChange={e => setForm(prev => ({ ...prev, author: e.target.value }))}
                    maxLength={32}
                  />
                </div>
              </div>

              <div className="editor-field">
                <label>摘要</label>
                <Input.TextArea
                  rows={2}
                  value={form.digest}
                  onChange={e => setForm(prev => ({ ...prev, digest: e.target.value }))}
                  maxLength={120}
                  showCount
                />
              </div>

              <div className="editor-field">
                <label>原文链接（content_source_url，选填）</label>
                <Input
                  value={form.content_source_url}
                  onChange={e => setForm(prev => ({ ...prev, content_source_url: e.target.value }))}
                  placeholder="选填，点击「阅读原文」后跳转的 URL"
                />
              </div>

              <div className="switch-row">
                <Space>
                  <Switch
                    checked={form.need_open_comment}
                    onChange={v => setForm(prev => ({ ...prev, need_open_comment: v }))}
                  />
                  <span>开启留言</span>
                </Space>
                <Space>
                  <Switch
                    checked={form.only_fans_can_comment}
                    disabled={!form.need_open_comment}
                    onChange={v => setForm(prev => ({ ...prev, only_fans_can_comment: v }))}
                  />
                  <span>仅粉丝可留言</span>
                </Space>
              </div>

              <Alert
                showIcon
                type="info"
                title="人工确认"
                description={
                  <Checkbox checked={submitConfirmed} onChange={e => setSubmitConfirmed(e.target.checked)}>
                    我已核对文章标题、正文排版与封面素材 ID，确认提交至微信公众号草稿箱（仅保存草稿，不会自动群发）
                  </Checkbox>
                }
              />
            </>
          )}
        </div>
      </Modal>
    </Spin>
  )
}
