import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Card, Checkbox, Collapse, Empty, Input, InputNumber, Modal,
  Popconfirm, Select, Space, Switch, Table, Tag, Tooltip, message,
  type TableColumnsType,
} from 'antd'
import {
  ApiOutlined, CheckCircleOutlined, CloseCircleOutlined, DeleteOutlined,
  EditOutlined, PlusOutlined, ReloadOutlined, RobotOutlined, StarFilled,
  StarOutlined, ThunderboltOutlined,
} from '@ant-design/icons'
import {
  api, errorMessage,
  type LlmModel, type LlmProvider, type ModelPreset, type ModelTestResult,
} from './api'

interface ModelFormState {
  name: string
  provider: LlmProvider
  base_url: string
  model_name: string
  api_key: string
  clear_api_key: boolean
  temperature: number
  max_tokens: number
  timeout_seconds: number
  system_prompt: string
  extra_headers_json: string
  is_default: boolean
  enabled: boolean
}

const PROVIDER_LABELS: Record<LlmProvider, { label: string; color: string; urlHint: string }> = {
  openai_compatible: {
    label: 'OpenAI 兼容',
    color: 'green',
    urlHint: '例如 https://api.openai.com/v1 或 https://api.deepseek.com/v1',
  },
  anthropic: {
    label: 'Anthropic',
    color: 'purple',
    urlHint: '例如 https://api.anthropic.com',
  },
  gemini: {
    label: 'Gemini',
    color: 'blue',
    urlHint: '例如 https://generativelanguage.googleapis.com',
  },
}

function emptyModelForm(): ModelFormState {
  return {
    name: '',
    provider: 'openai_compatible',
    base_url: 'https://api.openai.com/v1',
    model_name: '',
    api_key: '',
    clear_api_key: false,
    temperature: 0.7,
    max_tokens: 4096,
    timeout_seconds: 120,
    system_prompt: '',
    extra_headers_json: '',
    is_default: false,
    enabled: true,
  }
}

function modelToFormState(model: LlmModel): ModelFormState {
  return {
    name: model.name,
    provider: model.provider,
    base_url: model.base_url,
    model_name: model.model_name,
    api_key: '',
    clear_api_key: false,
    temperature: model.temperature,
    max_tokens: model.max_tokens,
    timeout_seconds: model.timeout_seconds,
    system_prompt: model.system_prompt || '',
    extra_headers_json: Object.keys(model.extra_headers || {}).length
      ? JSON.stringify(model.extra_headers, null, 2)
      : '',
    is_default: model.is_default,
    enabled: model.enabled,
  }
}

function formatDateTime(value: string) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

export function Models() {
  const [messageApi, contextHolder] = message.useMessage()
  const [models, setModels] = useState<LlmModel[]>([])
  const [presets, setPresets] = useState<ModelPreset[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')

  // Modal state
  const [modalOpen, setModalOpen] = useState(false)
  const [editingModel, setEditingModel] = useState<LlmModel | null>(null)
  const [form, setForm] = useState<ModelFormState>(emptyModelForm())
  const [saving, setSaving] = useState(false)
  const [testingModal, setTestingModal] = useState(false)
  const [modalTestResult, setModalTestResult] = useState<ModelTestResult | null>(null)

  // Row action states
  const [testingRowId, setTestingRowId] = useState<number | null>(null)
  const [busyRowId, setBusyRowId] = useState<number | null>(null)

  const loadModels = useCallback(async () => {
    setLoading(true)
    setLoadError('')
    try {
      const res = await api.models()
      setModels(res.items)
      setPresets(res.presets)
    } catch (err) {
      setLoadError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadModels()
  }, [loadModels])

  const stats = useMemo(() => {
    const enabledCount = models.filter(m => m.enabled).length
    const defaultModel = models.find(m => m.is_default && m.enabled) || models.find(m => m.enabled) || null
    return { total: models.length, enabledCount, defaultModel }
  }, [models])

  function openCreateModal() {
    setEditingModel(null)
    setForm({ ...emptyModelForm(), is_default: models.length === 0 })
    setModalTestResult(null)
    setModalOpen(true)
  }

  function openEditModal(record: LlmModel) {
    setEditingModel(record)
    setForm(modelToFormState(record))
    setModalTestResult(null)
    setModalOpen(true)
  }

  function applyPreset(preset: ModelPreset) {
    setForm(prev => ({
      ...prev,
      name: editingModel ? prev.name : preset.label,
      provider: preset.provider,
      base_url: preset.base_url,
      model_name: preset.model_name,
    }))
    setModalTestResult(null)
  }

  function buildPayloadFromForm() {
    let extraHeaders: Record<string, string> | undefined
    if (form.extra_headers_json.trim()) {
      try {
        const parsed = JSON.parse(form.extra_headers_json)
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          throw new Error('自定义请求头必须是 JSON 对象')
        }
        extraHeaders = parsed
      } catch (err) {
        throw new Error(`自定义请求头 JSON 格式错误：${errorMessage(err)}`)
      }
    } else {
      extraHeaders = {}
    }

    const payload: Record<string, unknown> = {
      name: form.name.trim(),
      provider: form.provider,
      base_url: form.base_url.trim(),
      model_name: form.model_name.trim(),
      temperature: form.temperature,
      max_tokens: form.max_tokens,
      timeout_seconds: form.timeout_seconds,
      system_prompt: form.system_prompt,
      extra_headers: extraHeaders,
      is_default: form.is_default,
      enabled: form.enabled,
    }
    if (form.clear_api_key) {
      payload.clear_api_key = true
    } else if (form.api_key.trim()) {
      payload.api_key = form.api_key.trim()
    } else if (!editingModel) {
      payload.api_key = ''
    }
    return payload
  }

  async function handleSave() {
    setSaving(true)
    try {
      const payload = buildPayloadFromForm()
      if (!String(payload.name || '').trim()) throw new Error('请填写模型显示名称')
      if (!String(payload.base_url || '').trim()) throw new Error('请填写模型接口地址')
      if (!String(payload.model_name || '').trim()) throw new Error('请填写模型标识（Model ID）')

      if (editingModel) {
        const res = await api.updateModel({ ...(payload as object), id: editingModel.id })
        messageApi.success(res.message)
      } else {
        const res = await api.createModel(payload as unknown as Parameters<typeof api.createModel>[0])
        messageApi.success(res.message)
      }
      setModalOpen(false)
      await loadModels()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  async function handleTestInModal() {
    setTestingModal(true)
    setModalTestResult(null)
    try {
      const payload = buildPayloadFromForm()
      const testBody = editingModel ? { ...payload, id: editingModel.id } : payload
      const res = await api.testModel(testBody as Parameters<typeof api.testModel>[0])
      setModalTestResult(res)
    } catch (err) {
      setModalTestResult({ ok: false, stage: 'validation', message: errorMessage(err) })
    } finally {
      setTestingModal(false)
    }
  }

  async function handleTestRow(record: LlmModel) {
    setTestingRowId(record.id)
    try {
      const res = await api.testModel({ id: record.id })
      if (res.ok) {
        messageApi.success(res.message)
      } else {
        messageApi.error(res.message)
      }
      await loadModels()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setTestingRowId(null)
    }
  }

  async function handleToggleEnabled(record: LlmModel, enabled: boolean) {
    setBusyRowId(record.id)
    try {
      await api.updateModel({ id: record.id, enabled })
      messageApi.success(enabled ? `已启用「${record.name}」` : `已停用「${record.name}」`)
      await loadModels()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setBusyRowId(null)
    }
  }

  async function handleSetDefault(record: LlmModel) {
    setBusyRowId(record.id)
    try {
      const res = await api.setDefaultModel(record.id)
      messageApi.success(res.message)
      await loadModels()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setBusyRowId(null)
    }
  }

  async function handleDelete(record: LlmModel) {
    setBusyRowId(record.id)
    try {
      const res = await api.deleteModel(record.id)
      messageApi.success(res.message)
      await loadModels()
    } catch (err) {
      messageApi.error(errorMessage(err))
    } finally {
      setBusyRowId(null)
    }
  }

  const columns: TableColumnsType<LlmModel> = [
    {
      title: '模型名称',
      dataIndex: 'name',
      width: 220,
      render: (_, record) => {
        const providerMeta = PROVIDER_LABELS[record.provider] || PROVIDER_LABELS.openai_compatible
        return (
          <div className="model-name-cell">
            <div className="draft-title-line">
              <span className="model-title">{record.name}</span>
              {record.is_default && <Tag color="gold" icon={<StarFilled />}>默认</Tag>}
              <Tag color={providerMeta.color}>{providerMeta.label}</Tag>
            </div>
            <div className="field-hint"><code>{record.model_name}</code></div>
          </div>
        )
      },
    },
    {
      title: '接口地址 / 密钥',
      dataIndex: 'base_url',
      render: (_, record) => (
        <div className="model-endpoint-cell">
          <div><code className="media-id-code">{record.base_url}</code></div>
          <div className="field-hint">
            密钥：{record.has_api_key ? <code>{record.api_key_masked}</code> : '未设置（适用于本地模型）'}
          </div>
        </div>
      ),
    },
    {
      title: '默认参数',
      key: 'params',
      width: 170,
      render: (_, record) => (
        <div className="field-hint">
          <div>温度：{record.temperature} · 上限：{record.max_tokens}</div>
          <div>超时：{record.timeout_seconds}s</div>
        </div>
      ),
    },
    {
      title: '最近连通测试',
      key: 'test',
      width: 155,
      render: (_, record) => {
        if (!record.last_test_status) return <Tag>未测试</Tag>
        const ok = record.last_test_status === 'ok'
        return (
          <Tooltip title={`${record.last_test_message}（${formatDateTime(record.last_tested_at)}）`}>
            <Tag color={ok ? 'success' : 'error'} icon={ok ? <CheckCircleOutlined /> : <CloseCircleOutlined />}>
              {ok ? '连接正常' : '连接失败'}
            </Tag>
          </Tooltip>
        )
      },
    },
    {
      title: '启用',
      dataIndex: 'enabled',
      width: 78,
      render: (enabled: boolean, record) => (
        <Switch
          size="small"
          checked={enabled}
          loading={busyRowId === record.id}
          onChange={checked => handleToggleEnabled(record, checked)}
        />
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 245,
      render: (_, record) => (
        <Space size={2} wrap>
          <Button
            size="small"
            type="link"
            icon={<ThunderboltOutlined />}
            loading={testingRowId === record.id}
            onClick={() => handleTestRow(record)}
          >
            测试
          </Button>
          {!record.is_default && (
            <Button
              size="small"
              type="link"
              icon={<StarOutlined />}
              loading={busyRowId === record.id}
              onClick={() => handleSetDefault(record)}
            >
              设默认
            </Button>
          )}
          <Button size="small" type="link" icon={<EditOutlined />} onClick={() => openEditModal(record)}>
            编辑
          </Button>
          <Popconfirm
            title={`删除模型「${record.name}」？`}
            description="删除后已生成的历史文章记录会保留模型名称快照，但无法再选用此配置。"
            okText="确认删除"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => handleDelete(record)}
          >
            <Button size="small" type="link" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  return (
    <>
      {contextHolder}

      <div className="draft-stats-grid">
        <Card size="small" title="已配置模型" extra={<code>SQLite</code>}>
          <div className="stat-row">
            <span className="stat-value">{stats.total}</span>
            <Tag color={stats.enabledCount > 0 ? 'success' : 'warning'}>
              已启用 {stats.enabledCount} 个
            </Tag>
          </div>
          <div className="stat-caption">密钥仅存储于本地 SQLite，接口和日志全程脱敏</div>
        </Card>

        <Card size="small" title="当前默认写作模型" extra={<RobotOutlined />}>
          <div className="stat-row">
            <span className="stat-value-sm">
              {stats.defaultModel ? stats.defaultModel.name : '尚未设置'}
            </span>
          </div>
          <div className="stat-caption">
            {stats.defaultModel ? <code>{stats.defaultModel.model_name}</code> : '请先新增模型并启用，AI 写作将自动选用默认模型'}
          </div>
        </Card>

        <Card size="small" title="支持接入协议" extra={<ApiOutlined />}>
          <div className="stat-row">
            <Space size={6} wrap>
              <Tag color="green">OpenAI 兼容</Tag>
              <Tag color="purple">Anthropic</Tag>
              <Tag color="blue">Gemini</Tag>
            </Space>
          </div>
          <div className="stat-caption">兼容 DeepSeek、通义千问、智谱、Kimi、Ollama 等服务</div>
        </Card>
      </div>

      <Card
        className="records"
        title={
          <Space>
            <RobotOutlined />
            <span>模型配置列表</span>
          </Space>
        }
        extra={
          <Space>
            <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={loadModels}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreateModal}>
              新增模型
            </Button>
          </Space>
        }
      >
        {loadError && (
          <div style={{ padding: 16 }}>
            <Alert showIcon type="error" title={loadError} />
          </div>
        )}
        <Table<LlmModel>
          columns={columns}
          rowKey="id"
          dataSource={models}
          loading={loading}
          pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
          scroll={{ x: 920 }}
          locale={{
            emptyText: loading ? null : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="尚未配置 AI 模型，点击右上角「新增模型」开始配置"
              >
                <Button type="primary" icon={<PlusOutlined />} onClick={openCreateModal}>
                  添加第一个模型
                </Button>
              </Empty>
            ),
          }}
        />
      </Card>

      <Modal
        title={editingModel ? `编辑模型 · ${editingModel.name}` : '新增 AI 模型'}
        open={modalOpen}
        width={680}
        onCancel={() => setModalOpen(false)}
        footer={
          <div className="modal-footer-split">
            <Button
              icon={<ThunderboltOutlined />}
              loading={testingModal}
              onClick={handleTestInModal}
            >
              测试连接
            </Button>
            <Space>
              <Button onClick={() => setModalOpen(false)}>取消</Button>
              <Button type="primary" loading={saving} onClick={handleSave}>
                {editingModel ? '保存修改' : '保存模型'}
              </Button>
            </Space>
          </div>
        }
      >
        <div className="editor-fields">
          {presets.length > 0 && (
            <div className="preset-bar">
              <span className="field-hint">常见厂商快速填充：</span>
              <Space size={6} wrap>
                {presets.map(preset => (
                  <Button
                    key={preset.id}
                    size="small"
                    onClick={() => applyPreset(preset)}
                  >
                    {preset.label}
                  </Button>
                ))}
              </Space>
            </div>
          )}

          <div className="two-columns">
            <div className="editor-field">
              <label>模型显示名称<span className="required-star">*</span></label>
              <Input
                value={form.name}
                onChange={e => setForm(prev => ({ ...prev, name: e.target.value }))}
                placeholder="例如：DeepSeek 写作主力 / GPT-4o"
                maxLength={80}
              />
            </div>
            <div className="editor-field">
              <label>接口协议<span className="required-star">*</span></label>
              <Select<LlmProvider>
                value={form.provider}
                onChange={provider => setForm(prev => ({ ...prev, provider }))}
                options={[
                  { value: 'openai_compatible', label: 'OpenAI 兼容 (/chat/completions)' },
                  { value: 'anthropic', label: 'Anthropic Messages (/v1/messages)' },
                  { value: 'gemini', label: 'Google Gemini (:generateContent)' },
                ]}
              />
            </div>
          </div>

          <div className="editor-field">
            <label>接口基础地址（Base URL）<span className="required-star">*</span></label>
            <Input
              value={form.base_url}
              onChange={e => setForm(prev => ({ ...prev, base_url: e.target.value }))}
              placeholder={PROVIDER_LABELS[form.provider].urlHint}
            />
            <div className="field-hint">{PROVIDER_LABELS[form.provider].urlHint}</div>
          </div>

          <div className="two-columns">
            <div className="editor-field">
              <label>模型标识（Model ID）<span className="required-star">*</span></label>
              <Input
                value={form.model_name}
                onChange={e => setForm(prev => ({ ...prev, model_name: e.target.value }))}
                placeholder="例如：deepseek-chat / gpt-4o / claude-3-7-sonnet-latest"
                maxLength={120}
              />
            </div>
            <div className="editor-field">
              <label>API Key</label>
              <Input.Password
                value={form.api_key}
                disabled={form.clear_api_key}
                onChange={e => setForm(prev => ({ ...prev, api_key: e.target.value }))}
                placeholder={
                  editingModel?.has_api_key
                    ? `已配置 (${editingModel.api_key_masked})，留空则保持不变`
                    : '输入 API Key（本地 Ollama 可留空）'
                }
                autoComplete="new-password"
              />
              {editingModel?.has_api_key && (
                <Checkbox
                  checked={form.clear_api_key}
                  onChange={e => setForm(prev => ({ ...prev, clear_api_key: e.target.checked, api_key: '' }))}
                >
                  清空已保存的 API Key
                </Checkbox>
              )}
            </div>
          </div>

          <div className="three-columns">
            <div className="editor-field">
              <label>默认温度（Temperature）</label>
              <InputNumber
                min={0}
                max={2}
                step={0.1}
                style={{ width: '100%' }}
                value={form.temperature}
                onChange={v => setForm(prev => ({ ...prev, temperature: typeof v === 'number' ? v : 0.7 }))}
              />
            </div>
            <div className="editor-field">
              <label>最大输出 Token</label>
              <InputNumber
                min={64}
                max={128000}
                step={512}
                style={{ width: '100%' }}
                value={form.max_tokens}
                onChange={v => setForm(prev => ({ ...prev, max_tokens: typeof v === 'number' ? v : 4096 }))}
              />
            </div>
            <div className="editor-field">
              <label>超时时间（秒）</label>
              <InputNumber
                min={5}
                max={600}
                step={10}
                style={{ width: '100%' }}
                value={form.timeout_seconds}
                onChange={v => setForm(prev => ({ ...prev, timeout_seconds: typeof v === 'number' ? v : 120 }))}
              />
            </div>
          </div>

          <div className="switch-row">
            <Space>
              <Switch
                checked={form.is_default}
                onChange={v => setForm(prev => ({ ...prev, is_default: v }))}
              />
              <span>设为默认写作模型</span>
            </Space>
            <Space>
              <Switch
                checked={form.enabled}
                onChange={v => setForm(prev => ({ ...prev, enabled: v }))}
              />
              <span>启用该模型</span>
            </Space>
          </div>

          <Collapse
            size="small"
            items={[
              {
                key: 'advanced',
                label: '高级选项（附加系统提示词 / 自定义请求头）',
                children: (
                  <div className="editor-fields">
                    <div className="editor-field">
                      <label>模型附加系统提示词（选填）</label>
                      <Input.TextArea
                        rows={3}
                        value={form.system_prompt}
                        onChange={e => setForm(prev => ({ ...prev, system_prompt: e.target.value }))}
                        placeholder="例如：输出始终保持克制理性的专栏写作风格，避免使用感叹号堆砌。"
                      />
                    </div>
                    <div className="editor-field">
                      <label>自定义 HTTP 请求头（JSON 对象，选填）</label>
                      <Input.TextArea
                        rows={2}
                        className="code-textarea"
                        value={form.extra_headers_json}
                        onChange={e => setForm(prev => ({ ...prev, extra_headers_json: e.target.value }))}
                        placeholder='{"HTTP-Referer": "https://your-site.example", "X-Title": "wechat-mp"}'
                      />
                    </div>
                  </div>
                ),
              },
            ]}
          />

          {modalTestResult && (
            <Alert
              showIcon
              type={modalTestResult.ok ? 'success' : 'error'}
              title={modalTestResult.ok ? '模型连通性测试通过' : `测试失败（${modalTestResult.stage}）`}
              description={modalTestResult.message}
            />
          )}
        </div>
      </Modal>
    </>
  )
}
