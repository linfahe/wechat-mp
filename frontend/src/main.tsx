import { lazy, Suspense, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'
import { Alert, Button, ConfigProvider, Form, Input, Spin } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { LockOutlined, UserOutlined } from '@ant-design/icons'
import { api, errorMessage, type Credentials } from './api'
import { Brand } from './Brand'
import './styles.css'

const Workspace = lazy(() => import('./Workspace'))

function Login() {
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function login(credentials: Credentials) {
    setLoading(true)
    setError('')
    try {
      await api.login(credentials)
      window.location.replace('/dashboard')
    } catch (err) {
      setError(errorMessage(err))
      setLoading(false)
    }
  }

  return (
    <main className="login-page">
      <title>登录 · 微信公众号工作台</title>
      <div className="login-panel">
        <div className="login-art"><Brand /></div>
        <section className="login-content">
          <h1>登录工作台</h1>
          <p>使用本地账号登录，管理公众号内容</p>
          <Form<Credentials> layout="vertical" requiredMark={false} onFinish={login} size="large">
            <Form.Item label="用户名" name="username" rules={[{ required: true, message: '请输入用户名' }]}>
              <Input prefix={<UserOutlined />} autoComplete="username" placeholder="请输入用户名" />
            </Form.Item>
            <Form.Item label="密码" name="password" rules={[{ required: true, message: '请输入密码' }]}>
              <Input.Password prefix={<LockOutlined />} autoComplete="current-password" placeholder="请输入密码" />
            </Form.Item>
            {error && <Alert showIcon type="error" title={error} />}
            <Button type="primary" block htmlType="submit" loading={loading}>登录</Button>
          </Form>
          <div className="login-hint">账号在项目根目录的 <code>.env</code> 文件中配置</div>
        </section>
      </div>
    </main>
  )
}

createRoot(document.getElementById('root')!).render(
  <ConfigProvider locale={zhCN} button={{ autoInsertSpace: false }} theme={{
    token: {
      colorPrimary: '#00845f',
      colorSuccess: '#00845f',
      colorText: '#182c30',
      colorTextSecondary: '#627376',
      colorBorder: '#d7e1df',
      colorBorderSecondary: '#e4ebe9',
      borderRadius: 8,
      borderRadiusLG: 14,
      controlHeight: 36,
      controlHeightLG: 44,
      fontFamily: 'inherit',
    },
    components: {
      Button: { primaryShadow: 'none' },
      Table: { headerBg: '#f6f9f8', headerColor: '#526568' },
    },
  }}>
    <BrowserRouter>
      <Suspense fallback={<Spin fullscreen />}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="*" element={<Workspace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  </ConfigProvider>,
)
