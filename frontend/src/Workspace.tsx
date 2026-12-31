import { useState } from 'react'
import { Link, NavLink, useLocation } from 'react-router'
import { Alert, Avatar, Button, Card, Descriptions, Result, Spin, Tag } from 'antd'
import {
  AppstoreOutlined, EditOutlined, FileTextOutlined, LogoutOutlined,
  RobotOutlined, SendOutlined, SettingOutlined, UserOutlined, WechatFilled,
} from '@ant-design/icons'
import { api, errorMessage, type Config } from './api'
import { Brand } from './Brand'
import { Dashboard } from './Dashboard'
import { Drafts } from './Drafts'
import { Models } from './Models'
import { RequestLogs } from './Records'
import { useResource } from './useResource'
import { Writing } from './Writing'

function Settings({ config }: { config: Config }) {
  return (
    <>
      <Card title="运行配置">
        <Descriptions column={1} size="small" items={[
          { key: 'account', label: '当前用户', children: config.user },
          { key: 'appid', label: '公众号 AppID', children: config.appid || '未配置' },
          { key: 'credentials', label: '公众号凭证', children: config.has_wechat_credentials ? '已配置' : '请在 .env 中填写 WECHAT_APPID 和 WECHAT_APPSECRET' },
          { key: 'db', label: '数据库', children: <code>{config.database_path}</code> },
        ]} />
        <Alert type="info" showIcon title="请为 APP_PASSWORD 和 APP_SESSION_SECRET 设置独立的强密码和长密钥。会话保存在内存中，服务重启后需重新登录。" />
      </Card>
      <RequestLogs />
    </>
  )
}

function Placeholder() {
  return (
    <Card>
      <Result
        icon={<SendOutlined />}
        title="发布流程"
        subTitle="草稿预览、发布前检查和发布记录尚未接入。"
      />
    </Card>
  )
}

const pages = [
  { path: '/dashboard', title: '工作台', icon: <AppstoreOutlined />, render: () => <Dashboard /> },
  { path: '/drafts', title: '草稿箱', icon: <FileTextOutlined />, render: () => <Drafts /> },
  { path: '/writing', title: 'AI 写作', icon: <EditOutlined />, render: () => <Writing /> },
  { path: '/models', title: '模型管理', icon: <RobotOutlined />, render: () => <Models /> },
  { path: '/publishing', title: '发布管理', icon: <SendOutlined />, render: () => <Placeholder /> },
  { path: '/settings', title: '系统设置', icon: <SettingOutlined />, render: (config: Config) => <Settings config={config} /> },
]

function UserMenu({ user }: { user: string }) {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function logout() {
    setLoading(true)
    try {
      await api.logout()
      window.location.replace('/login')
    } catch (err) {
      setError(errorMessage(err))
      setLoading(false)
    }
  }

  return (
    <div className="user-menu">
      <Avatar size={30} icon={<UserOutlined />} />
      <span className="username" title={user}>{user}</span>
      <Button type="text" size="small" icon={<LogoutOutlined />} loading={loading} onClick={logout}>退出</Button>
      {error && <Alert type="error" closable onClose={() => setError('')} title={error} />}
    </div>
  )
}

export default function Workspace() {
  const { pathname } = useLocation()
  const page = pages.find(item => item.path === pathname) ?? pages[0]
  const { data: config, error, refresh } = useResource(api.config)
  if (error) return <Result status="error" title={error} extra={<Button onClick={refresh}>重试</Button>} />
  if (!config) return <Spin fullscreen />

  return (
    <div className="app-shell">
      <title>{page.title + ' · 微信公众号工作台'}</title>
      <header className="app-header">
        <div className="header-inner">
          <Link to="/dashboard"><Brand /></Link>
          <nav className="main-nav" aria-label="主菜单">
            {pages.map(item => (
              <NavLink key={item.path} to={item.path}>{item.icon}{item.title}</NavLink>
            ))}
          </nav>
          <UserMenu user={config.user} />
        </div>
      </header>
      <div className="app-scroll" key={pathname}>
        <main className="container">
          <div className="page-heading">
            <h1>{page.title}</h1>
            {pathname === '/dashboard' && (
              <Link to="/settings" className="account-link">
                <Tag color={config.has_wechat_credentials ? 'success' : 'warning'} icon={<WechatFilled />}>
                  {config.has_wechat_credentials ? '公众号凭证已配置' : '公众号凭证未配置'}
                </Tag>
                {config.appid && <code>{config.appid}</code>}
              </Link>
            )}
          </div>
          {page.render(config)}
        </main>
      </div>
    </div>
  )
}
