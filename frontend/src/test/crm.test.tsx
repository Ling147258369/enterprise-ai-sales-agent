import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConfigProvider } from 'antd';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import type { Row, User } from '../api/client';

const customerId = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
const actor: User = { id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', version: 1, display_name: '销售小安', role: 'sales', csrf_token: 'csrf-fixture' };
const opportunity = { id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', customer_id: customerId, title: '云服务', amount: '100.00', stage: 'needs_confirmed', version: 2 };
const task = { id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', customer_id: customerId, title: '交付回访', status: 'open', assignee_id: actor.id, version: 3 };
const initialCustomer = { id: customerId, name: '远屿机械', owner_id: actor.id, industry: '制造', version: 1 };

function fixture(options: { loggedIn?: boolean; denied?: boolean; stale?: boolean; offline?: boolean } = {}) {
  let loggedIn = options.loggedIn ?? true;
  const customers: Row[] = [{...initialCustomer}];
  const opportunities = [{...opportunity}];
  const tasks = [{...task}];
  const success = (data: unknown, status = 200) => Response.json({ data, request_id: 'req-fixture' }, { status });
  const rejected = (status: number, code: string, message: string) => Response.json({ error: { code, message } }, { status });
  const paged = (items: unknown[]) => success({ items, next_cursor: null });

  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api/v1', '');
    if (path === '/auth/me') return loggedIn ? success(actor) : rejected(401, 'SESSION_REQUIRED', '请登录');
    if (path === '/auth/login') { loggedIn = true; return success(actor); }
    if (path === '/auth/logout') { loggedIn = false; return success({ logged_out: true }); }
    if (path === '/customers/owner-options') return success({ items: [actor] });
    if (path === '/customers') {
      if (options.offline) throw new TypeError('connection failed');
      if (options.denied) return rejected(403, 'FORBIDDEN', '当前账号无权查看客户');
      if (init?.method === 'POST') {
        const record = { ...JSON.parse(String(init.body)), id: 'fixture-created', owner_id: actor.id, version: 1 };
        customers.push(record);
        return success(record, 201);
      }
      return paged(customers);
    }
    if (path === '/customers/' + customerId) {
      if (init?.method === 'PATCH') {
        if (options.stale) return rejected(409, 'VERSION_CONFLICT', '数据已更新');
        Object.assign(customers[0], JSON.parse(String(init.body)), { version: 2 });
      }
      return success(customers[0]);
    }
    if (path === '/opportunities') return paged(opportunities);
    if (path === '/tasks') return paged(tasks);
    if (path === '/opportunities/' + opportunity.id + '/stage') {
      opportunities[0].stage = JSON.parse(String(init?.body)).stage;
      return success(opportunities[0]);
    }
    if (path === '/tasks/' + task.id + '/status') {
      tasks[0].status = JSON.parse(String(init?.body)).status;
      return success(tasks[0]);
    }
    throw new Error('Unexpected fixture request: ' + path);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function mount(path = '/customers') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const user = userEvent.setup({ delay: null });
  render(<QueryClientProvider client={client}>
    <ConfigProvider button={{ autoInsertSpace: false }}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}><App /></MemoryRouter>
    </ConfigProvider>
  </QueryClientProvider>);
  return user;
}

describe('CRM interface', () => {
  it('logs in, restores the session token from the server, and logs out', async () => {
    const fetchMock = fixture({ loggedIn: false });
    const user = mount('/');
    fireEvent.change(await screen.findByLabelText('邮箱'), { target: { value: 'sales1' } });
    fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'test-input-only' } });
    await user.click(screen.getByRole('button', { name: '登录' }));
    expect(await screen.findByRole('heading', { name: actor.display_name + '，你好' })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/login',
      expect.objectContaining({ body: expect.stringContaining('sales1@sales-copilot.example.com') }));
    await user.click(within(screen.getByRole('menu')).getByRole('link', { name: '我的客户' }));
    expect(await screen.findByRole('link', { name: initialCustomer.name })).toBeVisible();

    await user.click(screen.getByRole('button', { name: '退出登录' }));
    expect(await screen.findByRole('heading', { name: '欢迎回来' })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/logout',
      expect.objectContaining({ method: 'POST', headers: expect.objectContaining({ 'X-CSRF-Token': actor.csrf_token }) }));
  });

  it('loads customer rows and creates a new customer through the API', async () => {
    const fetchMock = fixture();
    const user = mount();
    expect(await screen.findByRole('link', { name: initialCustomer.name })).toBeVisible();
    await user.click(screen.getByRole('button', { name: '新建客户' }));
    const modal = await screen.findByRole('dialog', { name: '新建客户' });
    fireEvent.change(within(modal).getByLabelText('客户名称'), { target: { value: '测试客户' } });
    fireEvent.change(within(modal).getByLabelText('行业'), { target: { value: '物流' } });
    await user.click(within(modal).getByRole('button', { name: '保存' }));
    expect(await screen.findByRole('link', { name: '测试客户' })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/customers',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ name: '测试客户', industry: '物流' }) }));
  });

  it('updates the changed customer field with the current version', async () => {
    const fetchMock = fixture();
    const user = mount();
    await user.click(await screen.findByRole('button', { name: '编辑' }));
    const modal = await screen.findByRole('dialog', { name: '编辑客户' });
    const industry = within(modal).getByLabelText('行业');
    fireEvent.change(industry, { target: { value: '批发' } });
    await user.click(within(modal).getByRole('button', { name: '保存' }));
    expect(await screen.findByText('批发')).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/customers/' + customerId,
      expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ industry: '批发', version: 1 }) }));
  });

  it('shows a version conflict while retaining the edited form', async () => {
    fixture({ stale: true });
    const user = mount();
    await user.click(await screen.findByRole('button', { name: '编辑' }));
    const modal = await screen.findByRole('dialog', { name: '编辑客户' });
    const industry = within(modal).getByLabelText('行业');
    fireEvent.change(industry, { target: { value: '批发' } });
    await user.click(within(modal).getByRole('button', { name: '保存' }));
    expect(await within(modal).findByText(/记录已由其他人更新/)).toBeVisible();
    expect(industry).toHaveValue('批发');
  });

  it.each([
    { path: '/opportunities', button: '变更阶段', label: '商机阶段', next: '方案沟通',
      endpoint: '/api/v1/opportunities/' + opportunity.id + '/stage', body: { version: 2, stage: 'solution' } },
    { path: '/tasks', button: '更新状态', label: '任务状态', next: '进行中',
      endpoint: '/api/v1/tasks/' + task.id + '/status', body: { version: 3, status: 'in_progress' } },
  ])('updates a record workflow on $path', async ({ path, button, label, next, endpoint, body }) => {
    const fetchMock = fixture();
    const user = mount(path);
    const action = await screen.findByRole('button', { name: button });
    expect(await screen.findByText(initialCustomer.name, { selector: 'a' })).toHaveAttribute('href', '/customers/' + customerId);
    await user.click(action);
    const modal = await screen.findByRole('dialog', { name: button });
    fireEvent.mouseDown(within(modal).getByLabelText(label));
    const visibleOption = await screen.findByText(next, { selector: '.ant-select-item-option-content' });
    await user.click(visibleOption);
    await user.click(within(modal).getByRole('button', { name: '保存' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(endpoint,
      expect.objectContaining({ method: 'PATCH', body: JSON.stringify(body) })));
    expect(await screen.findByText(next, { selector: '.ant-tag' })).toBeVisible();
  });

  it('shows API permission errors with a retry control', async () => {
    fixture({ denied: true });
    mount();
    expect(await screen.findByText('当前账号无权查看客户')).toBeVisible();
    expect(screen.getByRole('button', { name: '重试' })).toBeVisible();
  });

  it('surfaces network failures on the customer list', async () => {
    fixture({ offline: true });
    mount();
    expect(await screen.findByText('无法连接服务，请检查网络和后端状态。')).toBeVisible();
  });
});
