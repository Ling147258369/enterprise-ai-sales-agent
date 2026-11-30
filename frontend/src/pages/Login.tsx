import { useState } from 'react';
import { Button, Checkbox, Form, Input, Typography } from 'antd';
import { DeploymentUnitOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import { Failure } from '../components/Feedback';
import { ThinkingSphere } from '../components/ThinkingSphere';

const accountKey = 'sales-copilot:remembered-account';

const demoAliases = new Set(['admin', 'manager', 'sales1', 'sales2', 'outside']);

function loginEmail(value: string) {
  const account = value.trim().toLowerCase();
  return demoAliases.has(account) ? account + '@sales-copilot.example.com' : account;
}

export function Login({ onLogin }: { onLogin: () => Promise<unknown> }) {
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [remembered] = useState(() => {
    try { return localStorage.getItem(accountKey) ?? ''; } catch { return ''; }
  });

  async function submit(values: { email: string; password: string; remember: boolean }) {
    setBusy(true);
    setError(undefined);
    try {
      await api('/auth/login', 'POST', { password: values.password, email: loginEmail(values.email) });
      try {
        if (values.remember) localStorage.setItem(accountKey, values.email.trim());
        else localStorage.removeItem(accountKey);
      } catch { /* Login also works with browser storage disabled. */ }
      await onLogin();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }

  return <main className="copilot-login">
    <section className="copilot-login-story">
      <div className="copilot-wordmark"><DeploymentUnitOutlined /> Sales Copilot AI</div>
      <ThinkingSphere busy={busy} />
    </section>
    <section className="copilot-login-form">
      <Typography.Title level={2}>欢迎回来</Typography.Title>
      {error !== undefined && <Failure error={error} />}
      <Form colon={false} layout="vertical" size="large"
        initialValues={{ email: remembered, remember: Boolean(remembered) }}
        onFinish={(values) => void submit(values)}>
        <Form.Item name="email" label="邮箱" rules={[
          { required: true, message: '请输入邮箱或演示账号' },
          { type: 'email', transform: loginEmail, message: '请输入有效邮箱或演示账号' },
        ]}>
          <Input autoComplete="username" placeholder="邮箱或演示账号，例如 sales1" />
        </Form.Item>
        <Form.Item name="password" label="密码" rules={[{ required: true, message: '请输入密码' }]}>
          <Input.Password autoComplete="current-password" />
        </Form.Item>
        <Form.Item name="remember" valuePropName="checked"><Checkbox>记住账号</Checkbox></Form.Item>
        <Button block type="primary" htmlType="submit" loading={busy}>登录</Button>
      </Form>
    </section>
  </main>;
}
