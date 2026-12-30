import { Alert, Button, Card, Empty, Table, Tag, type TableColumnsType } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { api, type Draft, type RequestLog } from './api'
import { useResource } from './useResource'

function formatTime(value: number | string | null) {
  if (!value) return '—'
  return new Date(typeof value === 'number' ? value * 1000 : value)
    .toLocaleString('zh-CN', { hour12: false })
}

const draftColumns: TableColumnsType<Draft> = [
  { title: '标题', dataIndex: 'title', render: title => title || '无标题' },
  { title: '作者', dataIndex: 'author', width: '16%', render: author => author || '—' },
  { title: '更新时间', dataIndex: 'update_time', width: 185, render: formatTime },
  { title: 'media_id', dataIndex: 'media_id', width: '30%', render: id => <code>{id}</code> },
]

const logColumns: TableColumnsType<RequestLog> = [
  { title: '时间', dataIndex: 'created_at', width: 185, render: formatTime },
  { title: '操作', dataIndex: 'operation', width: 160 },
  { title: '结果', dataIndex: 'success', width: 88, render: ok => <Tag color={ok ? 'success' : 'error'}>{ok ? '成功' : '失败'}</Tag> },
  { title: '错误', dataIndex: 'error_message', render: message => message || '—' },
]

type Resource<T> = ReturnType<typeof useResource<{ items: T[] }>>

interface RecordsProps<T> {
  title: string
  columns: TableColumnsType<T>
  rowKey: string
  emptyText: string
  resource: Resource<T>
}

function Records<T extends object>({ title, columns, rowKey, emptyText, resource }: RecordsProps<T>) {
  const { loading, data, error, refresh } = resource
  return (
    <Card
      title={title}
      className="records"
      extra={<Button size="small" type="text" icon={<ReloadOutlined />} onClick={refresh} loading={loading}>刷新</Button>}
    >
      {error && <Alert showIcon type="error" title={error} />}
      <Table<T>
        columns={columns}
        rowKey={rowKey}
        dataSource={data?.items}
        loading={loading}
        pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
        scroll={{ x: 680 }}
        locale={{ emptyText: loading || error ? null : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText} /> }}
      />
    </Card>
  )
}

export function DraftList({ resource }: { resource: Resource<Draft> }) {
  return <Records title="已保存草稿" rowKey="media_id" emptyText="暂无本地草稿" columns={draftColumns} resource={resource} />
}

export function LocalDrafts() {
  const drafts = useResource(api.drafts)
  return <DraftList resource={drafts} />
}

export function RequestLogs() {
  const logs = useResource(api.logs)
  return <Records title="最近接口调用" rowKey="id" emptyText="暂无接口调用记录" columns={logColumns} resource={logs} />
}
