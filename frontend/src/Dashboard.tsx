import { useState } from 'react'
import { Link } from 'react-router'
import { Alert, Button, Card, Checkbox, Form, InputNumber, Space, Spin, Tag } from 'antd'
import { ApiOutlined, CodeOutlined, EditOutlined, FileTextOutlined, NumberOutlined, RobotOutlined, SafetyOutlined } from '@ant-design/icons'
import { api, errorMessage, type DraftResult, type WechatActionResult } from './api'
import { DraftList } from './Records'
import { useResource } from './useResource'

interface CheckForm {
  offset: number
  count: number
  omitContent: boolean
}

type DiagnosticResult = DraftResult & {
  endpoint?: string
  local_count?: number
  is_open?: boolean | null
}

function CheckResult({ result, loading }: { result?: DiagnosticResult; loading: boolean }) {
  const label = loading ? '验证中' : !result ? '等待验证' : result.ok ? '验证成功' : '验证失败'
  const color = loading ? 'processing' : !result ? 'default' : result.ok ? 'success' : 'error'

  function summaryText(res: DiagnosticResult) {
    if (!res.ok) return res.message
    if (res.endpoint === 'draft/batchget') {
      return `获取 ${res.item_count} 条，保存 ${res.saved_count} 条，微信共 ${res.total_count} 条`
    }
    return res.message
  }

  return (
    <Card title="验证结果" extra={<Space size={8}>{result?.endpoint && <code>{result.endpoint}</code>}<Tag color={color}>{label}</Tag></Space>}>
      <div aria-live="polite">
        {loading || !result ? (
          <div className="waiting">
            {loading ? <Spin /> : <CodeOutlined />}
            {loading ? '正在请求微信接口…' : '验证后将在这里显示接口返回结果'}
          </div>
        ) : (
          <>
            <Alert
              showIcon
              type={result.ok ? 'success' : 'error'}
              title={summaryText(result)}
              description={!result.ok && `阶段 ${result.stage} · 错误码 ${result.error_code ?? '未知'}`}
            />
            <details>
              <summary>查看完整响应</summary>
              <pre>{JSON.stringify(result, null, 2)}</pre>
            </details>
          </>
        )}
      </div>
    </Card>
  )
}

export function Dashboard() {
  const drafts = useResource(api.drafts)
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<DiagnosticResult>()

  async function runDiagnostic(endpoint: string, action: () => Promise<WechatActionResult>, refreshDrafts = false) {
    setLoading(true)
    try {
      const response = await action()
      setResult({ ...response, endpoint })
      if (response.ok && refreshDrafts) drafts.refresh()
    } catch (err) {
      setResult({ ok: false, stage: 'request', error_code: 'REQUEST_FAILED', message: errorMessage(err), endpoint })
    } finally {
      setLoading(false)
    }
  }

  async function verify({ offset, count, omitContent }: CheckForm) {
    await runDiagnostic(
      'draft/batchget',
      () => api.checkDrafts({ offset, count, no_content: omitContent ? 1 : 0 }),
      true,
    )
  }

  return (
    <>
      <div className="two-columns">
        <Card title="草稿箱接口验证" extra={<code>draft/*</code>}>
          <Form<CheckForm>
            layout="vertical"
            requiredMark={false}
            initialValues={{ offset: 0, count: 1, omitContent: true }}
            onFinish={verify}
          >
            <div className="number-fields">
              <Form.Item label="起始位置" name="offset"
                rules={[{ required: true, type: 'integer', min: 0, message: '请输入非负整数' }]}>
                <InputNumber min={0} precision={0} />
              </Form.Item>
              <Form.Item label="获取数量" name="count"
                rules={[{ required: true, type: 'integer', min: 1, max: 20, message: '请输入 1 到 20 的整数' }]}>
                <InputNumber min={1} max={20} precision={0} />
              </Form.Item>
            </div>
            <div className="form-actions">
              <Form.Item name="omitContent" valuePropName="checked" noStyle>
                <Checkbox>不返回正文内容</Checkbox>
              </Form.Item>
              <Button type="primary" htmlType="submit" loading={loading} icon={<ApiOutlined />}>验证 batchget</Button>
            </div>
          </Form>
          <div className="quick-checks">
            <Space wrap>
              <Button
                size="small"
                icon={<NumberOutlined />}
                loading={loading}
                onClick={() => runDiagnostic('draft/count', () => api.draftCount(true))}
              >
                查询总数 (draft/count)
              </Button>
              <Button
                size="small"
                icon={<SafetyOutlined />}
                loading={loading}
                onClick={() => runDiagnostic('draft/switch', () => api.switchDraft(true, false, true))}
              >
                检查开关 (draft/switch)
              </Button>
              <Link to="/drafts">
                <Button size="small" type="link" icon={<FileTextOutlined />}>草稿箱管理</Button>
              </Link>
              <Link to="/models">
                <Button size="small" type="link" icon={<RobotOutlined />}>配置 AI 模型</Button>
              </Link>
              <Link to="/writing">
                <Button size="small" type="link" icon={<EditOutlined />}>开始 AI 写作</Button>
              </Link>
            </Space>
          </div>
        </Card>
        <CheckResult loading={loading} result={result} />
      </div>
      <DraftList resource={drafts} />
    </>
  )
}
