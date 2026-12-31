export interface Credentials {
  username: string
  password: string
}

export interface Config {
  user: string
  has_wechat_credentials: boolean
  appid: string
  database_path: string
}

export interface DraftImageItem {
  image_media_id: string
}

export interface DraftArticle {
  article_type?: 'news' | 'newspic'
  title: string
  author?: string
  digest?: string
  content: string
  content_source_url?: string
  thumb_media_id?: string
  need_open_comment?: number
  only_fans_can_comment?: number
  pic_crop_235_1?: string
  pic_crop_1_1?: string
  image_info?: {
    image_list: DraftImageItem[]
  }
  cover_info?: Record<string, unknown>
  product_info?: Record<string, unknown>
  url?: string
  thumb_url?: string
}

export interface Draft {
  media_id: string
  title: string
  author: string
  digest?: string
  content_url?: string
  update_time: number | null
  fetched_at?: string
  article_count?: number
  article_type?: string
  has_content?: boolean
}

export interface DraftDetail extends Draft {
  news_item: DraftArticle[]
  raw_json?: string
}

export interface RequestLog {
  id: number
  created_at: string
  operation: string
  success: number
  error_code: number | null
  error_message: string
}

export interface DraftQuery {
  offset: number
  count: number
  no_content: number
}

export interface WechatActionResult {
  ok: boolean
  stage: string
  message: string
  error_code?: number | string | null
  response?: Record<string, unknown>
}

export interface DraftResult extends WechatActionResult {
  saved_count?: number
  total_count?: number
  item_count?: number
  items?: unknown[]
}

export interface DraftCountResult extends WechatActionResult {
  total_count?: number
  local_count?: number
}

export interface DraftDetailResult extends WechatActionResult {
  media_id?: string
  news_item?: DraftArticle[]
  draft?: DraftDetail
}

export interface DraftCreateResult extends WechatActionResult {
  media_id?: string
  article_count?: number
  draft?: DraftDetail
}

export interface DraftUpdateResult extends WechatActionResult {
  media_id?: string
  index?: number
  draft?: DraftDetail
}

export interface DraftDeleteResult extends WechatActionResult {
  media_id?: string
  local_deleted?: boolean
}

export interface DraftSwitchResult extends WechatActionResult {
  checkonly?: boolean
  is_open?: boolean | null
  deprecated?: boolean
}

export interface DraftSyncResult extends WechatActionResult {
  total_count?: number
  fetched_count?: number
  saved_count?: number
  pruned_count?: number
  pages?: number
}

export type LlmProvider = 'openai_compatible' | 'anthropic' | 'gemini'

export interface ModelPreset {
  id: string
  label: string
  provider: LlmProvider
  base_url: string
  model_name: string
  requires_key: boolean
}

export interface LlmModel {
  id: number
  name: string
  provider: LlmProvider
  base_url: string
  model_name: string
  has_api_key: boolean
  api_key_masked: string
  temperature: number
  max_tokens: number
  timeout_seconds: number
  system_prompt: string
  extra_headers: Record<string, string>
  is_default: boolean
  enabled: boolean
  last_test_status: string
  last_test_message: string
  last_tested_at: string
  created_at: string
  updated_at: string
}

export interface ModelUpsertPayload {
  id?: number
  name: string
  provider: LlmProvider
  base_url: string
  model_name: string
  api_key?: string
  clear_api_key?: boolean
  temperature?: number
  max_tokens?: number
  timeout_seconds?: number
  system_prompt?: string
  extra_headers?: Record<string, string> | string
  is_default?: boolean
  enabled?: boolean
}

export interface ModelTestResult extends WechatActionResult {
  latency_ms?: number
  model?: string
  reply_preview?: string
  usage?: Record<string, number>
  model_record?: LlmModel | null
}

export interface WechatTheme {
  id: string
  name: string
  description: string
  accent: string
}

export interface ReusableThumb {
  thumb_media_id: string
  title: string
  draft_media_id: string
}

export interface WritingOutlineSection {
  heading: string
  key_points: string[]
}

export interface WritingOutlineData {
  title_options: string[]
  digest_hint: string
  angle: string
  sections: WritingOutlineSection[]
  open_questions: string[]
}

export interface WritingReviewIssue {
  category: 'fact' | 'logic' | 'style' | 'copyright' | 'sensitive' | 'format'
  severity: 'low' | 'medium' | 'high' | 'critical'
  location: string
  message: string
  suggestion: string
  needs_human_decision: boolean
}

export interface WritingReviewData {
  approved?: boolean
  summary?: string
  issues?: WritingReviewIssue[]
  publish_blockers?: string[]
  human_approved?: boolean
  human_approved_by?: string
  human_approved_at?: string
}

export interface WritingArticle {
  id: number
  draft_name: string
  title: string
  subtitle: string
  author: string
  digest: string
  topic: string
  idea_notes: string
  tags: string[]
  audience: string
  tone: string
  target_length: 'short' | 'medium' | 'long' | string
  research_notes: string
  style_constraints: string
  outline: WritingOutlineSection[]
  sections: Array<{ heading: string; paragraphs: string[] }>
  content_markdown: string
  content_html: string
  theme: string
  sources: string[]
  open_questions: string[]
  self_check: {
    facts_need_review?: string[]
    format_notes?: string[]
  }
  review: WritingReviewData
  review_status: 'unreviewed' | 'reviewing' | 'needs_revision' | 'approved' | string
  status: 'idea' | 'outlined' | 'drafting' | 'waiting_review' | 'approved' | 'draft_saved' | 'failed' | string
  version_number: number
  iteration_count: number
  model_id: number | null
  model_name: string
  model_display_name: string
  prompt_version: string
  token_usage: Record<string, number>
  cover_prompt: string
  cover_prompts: CoverPromptCandidate[]
  thumb_media_id: string
  content_source_url: string
  need_open_comment: boolean
  only_fans_can_comment: boolean
  wechat_media_id: string
  submitted_at: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface WritingRevision {
  id: number
  article_id: number
  version_number: number
  action_type: 'generate' | 'regenerate' | 'rewrite' | 'manual_edit' | 'restore' | string
  note: string
  title: string
  subtitle: string
  digest: string
  content_markdown: string
  content_html: string
  theme: string
  outline: WritingOutlineSection[]
  sources: string[]
  open_questions: string[]
  model_id: number | null
  model_name: string
  model_display_name: string
  prompt_version: string
  token_usage: Record<string, number>
  created_by: string
  created_at: string
}

export interface TitleCandidate {
  title: string
  angle: string
  reason: string
  length: number
}

export interface DigestCandidate {
  digest: string
  style: string
  subtitle: string
  length: number
}

export interface CoverPromptCandidate {
  style: string
  aspect_ratio: string
  concept: string
  prompt_zh: string
  prompt_en: string
  negative_prompt: string
  color_palette: string
  composition_tip: string
}

export interface WritingTask {
  id: number
  article_id: number | null
  task_type: string
  status: string
  model_id: number | null
  model_name: string
  prompt_version: string
  input: Record<string, unknown>
  output: Record<string, unknown>
  error_stage: string
  error_message: string
  token_usage: Record<string, number>
  duration_ms: number
  created_at: string
  updated_at: string
}

export interface WritingMeta {
  themes: WechatTheme[]
  models: LlmModel[]
  default_model_id: number | null
  reusable_thumbs: ReusableThumb[]
  has_wechat_credentials: boolean
}

export interface WritingActionResult extends WechatActionResult {
  article?: WritingArticle
  revisions?: WritingRevision[]
  outline?: WritingOutlineData
  review?: WritingReviewData
  warnings?: string[]
  task_id?: number
  latency_ms?: number
  token_usage?: Record<string, number>
  tasks?: WritingTask[]
}

export interface TitleGenerateResult extends WechatActionResult {
  candidates: TitleCandidate[]
  warnings?: string[]
  task_id?: number
  latency_ms?: number
  token_usage?: Record<string, number>
  tasks?: WritingTask[]
}

export interface DigestGenerateResult extends WechatActionResult {
  candidates: DigestCandidate[]
  warnings?: string[]
  task_id?: number
  latency_ms?: number
  token_usage?: Record<string, number>
  tasks?: WritingTask[]
}

export interface CoverPromptGenerateResult extends WechatActionResult {
  article?: WritingArticle
  candidates: CoverPromptCandidate[]
  warnings?: string[]
  task_id?: number
  latency_ms?: number
  token_usage?: Record<string, number>
  tasks?: WritingTask[]
}

export interface MermaidDiagram {
  id: string
  source: string
  line: number
  error: string
}

export interface WritingSubmitResult extends WechatActionResult {
  mode?: 'add' | 'update'
  media_id?: string
  article?: WritingArticle
  draft?: DraftDetail
  task_id?: number
  tasks?: WritingTask[]
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : '请求失败，请稍后重试'
}

interface RequestOptions {
  body?: object
  allowWechatError?: boolean
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const endpoint = path.startsWith('/') ? path : '/api/' + path
  const response = await fetch(endpoint, options.body ? {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(options.body),
  } : undefined).catch(() => {
    throw new Error('无法连接本地服务，请检查服务是否正在运行')
  })

  if (response.status === 401 && endpoint !== '/login' && endpoint !== '/api/login') {
    window.location.replace('/login')
    throw new Error('登录已过期，请重新登录')
  }
  const data = await response.json().catch(() => {
    throw new Error(`服务器返回了无效响应（HTTP ${response.status}）`)
  })
  if (response.status === 400 && options.allowWechatError) return data
  if (!response.ok || !data.ok) {
    const code = data.error_code ? `（错误码 ${data.error_code}）` : ''
    throw new Error((data.message || `请求失败（HTTP ${response.status}）`) + code)
  }
  return data
}

export const api = {
  login: (credentials: Credentials) => request<{ username: string }>('/login', { body: credentials }),
  logout: () => request('/logout', { body: {} }),
  config: () => request<Config>('config'),
  drafts: (params?: { limit?: number; offset?: number; q?: string }) => {
    const search = new URLSearchParams()
    if (params?.limit) search.set('limit', String(params.limit))
    if (params?.offset) search.set('offset', String(params.offset))
    if (params?.q) search.set('q', params.q)
    const suffix = search.toString() ? `?${search.toString()}` : ''
    return request<{ items: Draft[]; total: number }>(`drafts/local${suffix}`)
  },
  localDraftDetail: (mediaId: string) =>
    request<{ draft: DraftDetail }>(`drafts/local/detail?media_id=${encodeURIComponent(mediaId)}`),
  logs: () => request<{ items: RequestLog[] }>('logs'),
  checkDrafts: (query: DraftQuery) =>
    request<DraftResult>('wechat/drafts/batchget', { body: query, allowWechatError: true }),
  draftCount: (allowWechatError = false) =>
    request<DraftCountResult>('wechat/drafts/count', { allowWechatError }),
  getWechatDraft: (mediaId: string) =>
    request<DraftDetailResult>('wechat/drafts/get', { body: { media_id: mediaId } }),
  addDraft: (articles: DraftArticle[]) =>
    request<DraftCreateResult>('wechat/drafts/add', { body: { articles } }),
  updateDraft: (mediaId: string, index: number, articles: DraftArticle) =>
    request<DraftUpdateResult>('wechat/drafts/update', { body: { media_id: mediaId, index, articles } }),
  deleteDraft: (mediaId: string, confirmed: boolean) =>
    request<DraftDeleteResult>('wechat/drafts/delete', { body: { media_id: mediaId, confirmed } }),
  switchDraft: (checkonly: boolean, confirmed = false, allowWechatError = false) =>
    request<DraftSwitchResult>('wechat/drafts/switch', {
      body: { checkonly, confirmed },
      allowWechatError,
    }),
  syncDrafts: (options: { no_content?: number; prune_missing?: boolean } = {}) =>
    request<DraftSyncResult>('wechat/drafts/sync', { body: options }),

  // Model Management
  models: (enabledOnly = false) =>
    request<{ items: LlmModel[]; presets: ModelPreset[] }>(`models${enabledOnly ? '?enabled_only=1' : ''}`),
  createModel: (payload: ModelUpsertPayload) =>
    request<{ model: LlmModel; message: string }>('models/create', { body: payload }),
  updateModel: (payload: Partial<ModelUpsertPayload> & { id: number }) =>
    request<{ model: LlmModel; message: string }>('models/update', { body: payload }),
  deleteModel: (id: number) =>
    request<{ id: number; message: string }>('models/delete', { body: { id } }),
  setDefaultModel: (id: number) =>
    request<{ model: LlmModel; message: string }>('models/set-default', { body: { id } }),
  testModel: (payload: Partial<ModelUpsertPayload> & { id?: number }) =>
    request<ModelTestResult>('models/test', { body: payload, allowWechatError: true }),

  // AI Writing
  writingMeta: () => request<WritingMeta>('writing/meta'),
  writingArticles: (params?: { limit?: number; offset?: number; q?: string; status?: string }) => {
    const search = new URLSearchParams()
    if (params?.limit) search.set('limit', String(params.limit))
    if (params?.offset) search.set('offset', String(params.offset))
    if (params?.q) search.set('q', params.q)
    if (params?.status) search.set('status', params.status)
    const suffix = search.toString() ? `?${search.toString()}` : ''
    return request<{ items: WritingArticle[]; total: number }>(`writing/articles${suffix}`)
  },
  writingArticleDetail: (id: number) =>
    request<{ article: WritingArticle; tasks: WritingTask[]; revisions: WritingRevision[] }>(`writing/articles/detail?id=${id}`),
  createWritingArticle: (payload: Partial<WritingArticle>) =>
    request<{ article: WritingArticle; revisions: WritingRevision[]; tasks: WritingTask[]; message: string }>(
      'writing/articles/create',
      { body: payload },
    ),
  updateWritingArticle: (
    payload: Partial<WritingArticle> & {
      id: number
      rerender_html?: boolean
      save_snapshot?: boolean
      snapshot_note?: string
    },
  ) =>
    request<{ article: WritingArticle; revisions: WritingRevision[]; message: string }>(
      'writing/articles/update',
      { body: payload },
    ),
  deleteWritingArticle: (id: number) =>
    request<{ id: number; message: string }>('writing/articles/delete', { body: { id } }),
  restoreWritingRevision: (articleId: number, revisionId: number) =>
    request<{ article: WritingArticle; revisions: WritingRevision[]; message: string }>(
      'writing/revisions/restore',
      { body: { article_id: articleId, revision_id: revisionId } },
    ),
  renderWritingHtml: (payload: { content_markdown: string; theme: string; subtitle?: string; content_html?: string }) =>
    request<{ content_html: string; char_count: number; byte_size: number; mermaid_diagrams: MermaidDiagram[] }>(
      'writing/render-html', { body: payload },
    ),
  generateWritingOutline: (payload: Record<string, unknown>) =>
    request<WritingActionResult>('writing/outline', { body: payload }),
  generateWritingArticle: (payload: Record<string, unknown>) =>
    request<WritingActionResult>('writing/generate', { body: payload }),
  rewriteWritingArticle: (payload: {
    article_id: number
    instruction: string
    rewrite_mode?: string
    model_id?: number | null
  }) => request<WritingActionResult>('writing/rewrite', { body: payload }),
  generateWritingTitles: (payload: {
    article_id?: number
    model_id?: number | null
    topic?: string
    idea_notes?: string
    title?: string
    content_markdown?: string
    tone?: string
    audience?: string
    extra_requirement?: string
    count?: number
  }) => request<TitleGenerateResult>('writing/generate-title', { body: payload }),
  generateWritingDigests: (payload: {
    article_id?: number
    model_id?: number | null
    title?: string
    topic?: string
    idea_notes?: string
    content_markdown?: string
    tone?: string
    extra_requirement?: string
    count?: number
  }) => request<DigestGenerateResult>('writing/generate-digest', { body: payload }),
  generateWritingCoverPrompts: (payload: {
    article_id?: number
    model_id?: number | null
    title?: string
    topic?: string
    digest?: string
    idea_notes?: string
    content_markdown?: string
    tone?: string
    aspect_ratio?: string
    visual_style?: string
    extra_requirement?: string
    count?: number
  }) => request<CoverPromptGenerateResult>('writing/generate-cover-prompt', { body: payload }),
  reviewWritingArticle: (payload: { article_id: number; model_id?: number | null }) =>
    request<WritingActionResult>('writing/review', { body: payload }),
  approveWritingArticle: (articleId: number, approved: boolean) =>
    request<{ article: WritingArticle; message: string }>('writing/approve', {
      body: { article_id: articleId, approved },
    }),
  submitWritingToDraft: (payload: {
    article_id: number
    confirmed: boolean
    mode?: 'add' | 'update'
    title?: string
    author?: string
    digest?: string
    thumb_media_id?: string
    content_source_url?: string
    need_open_comment?: boolean
    only_fans_can_comment?: boolean
    content_html?: string
    mermaid_images?: Record<string, string>
    theme?: string
  }) => request<WritingSubmitResult>('writing/submit-draft', { body: payload }),
}
