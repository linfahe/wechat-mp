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

export interface Draft {
  media_id: string
  title: string
  author: string
  update_time: number | null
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

export interface DraftResult {
  ok: boolean
  stage: string
  message: string
  error_code?: number | string | null
  saved_count?: number
  total_count?: number
  item_count?: number
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : '请求失败，请稍后重试'
}

async function request<T>(path: string, body?: object): Promise<T> {
  const endpoint = path.startsWith('/') ? path : '/api/' + path
  const response = await fetch(endpoint, body && {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).catch(() => {
    throw new Error('无法连接本地服务，请检查服务是否正在运行')
  })

  if (response.status === 401 && endpoint !== '/login' && endpoint !== '/api/login') {
    window.location.replace('/login')
    throw new Error('登录已过期，请重新登录')
  }
  const data = await response.json().catch(() => {
    throw new Error(`服务器返回了无效响应（HTTP ${response.status}）`)
  })
  // Keep the structured WeChat response for the diagnostic view.
  if (response.status === 400 && endpoint === '/api/wechat/drafts/batchget') return data
  if (!response.ok || !data.ok) {
    throw new Error(data.message || `请求失败（HTTP ${response.status}）`)
  }
  return data
}

export const api = {
  login: (credentials: Credentials) => request<{ username: string }>('/login', credentials),
  logout: () => request('/logout', {}),
  config: () => request<Config>('config'),
  drafts: () => request<{ items: Draft[] }>('drafts/local'),
  logs: () => request<{ items: RequestLog[] }>('logs'),
  checkDrafts: (query: DraftQuery) => request<DraftResult>('wechat/drafts/batchget', query),
}
