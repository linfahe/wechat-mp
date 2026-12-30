import { useState } from 'react'
import { Alert, Button, Card, Checkbox, Form, InputNumber, Spin, Tag } from 'antd'
import { ApiOutlined, CodeOutlined } from '@ant-design/icons'
import { api, errorMessage, type DraftResult } from './api'
import { DraftList } from './Records'
import { useResource } from './useResource'

interface CheckForm {
  offset: number
  count: number
  omitContent: boolean
}

function CheckResult({ result, loading }: { result?: DraftResult, loading: boolean }) {
  const label = loading ? '验证中' : !result ? '等待验证' : result.ok ? '验证成功' : '验证失败'
  const color = loading ? 'processing' : !result ? 'default' : result.ok ? 'success' : 'error'
  return (
    <Card title="验证结果" extra={<Tag color={color}>{label}</Tag>}>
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
              title={result.ok ? `获取 ${result.item_count} 条，保存 ${result.saved_count} 条，微信共 ${result.total_count} 条` : result.message}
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
  const [result, setResult] = useState<DraftResult>()

  async function verify({ offset, count, omitContent }: CheckForm) {
    setLoading(true)
    try {
      const response = await api.checkDrafts({ offset, count, no_content: omitContent ? 1 : 0 })
      setResult(response)
      if (response.ok) drafts.refresh()
    } catch (err) {
      setResult({ ok: false, stage: 'request', error_code: 'REQUEST_FAILED', message: errorMessage(err) })
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <div className="two-columns">
        <Card title="草稿箱权限验证" extra={<code>draft/batchget</code>}>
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
              <Button type="primary" htmlType="submit" loading={loading} icon={<ApiOutlined />}>开始验证</Button>
            </div>
          </Form>
        </Card>
        <CheckResult loading={loading} result={result} />
      </div>
      <DraftList resource={drafts} />
    </>
  )
}
