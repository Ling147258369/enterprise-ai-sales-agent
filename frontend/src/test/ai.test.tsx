import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConfigProvider } from 'antd';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import type { Run } from '../api/ai';
import type { User } from '../api/client';
import type { Approval, SalesResult } from '../api/sales';

const customerId = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
const sales: User = { id: 'sales-test', display_name: '销售测试', role: 'sales', version: 1, csrf_token: 'csrf-fixture' };
const admin: User = { ...sales, id: 'admin-test', role: 'admin' };
const empty = { items: [], next_cursor: null };
const pending: Run = {
  id: 'run-test', conversation_id: 'conversation-test', customer_id: customerId, intent: 'customer_analysis',
  status: 'pending', step: null, created_at: '2026-11-24T06:00:00Z', model_name: 'test-model',
  error_code: null, error_message: null, duration_ms: null, result_expires_at: '2026-12-01T06:00:00Z',
};
const doc = {
  id: 'document-test', name: 'atlas.md', file_type: 'md', size_bytes: 123, status: 'ready',
  visibility: 'company', created_at: pending.created_at, content_version: 1, version: 3, chunk_count: 1,
};

class Events extends EventTarget {
  static connections: Events[] = [];
  onopen: () => void = () => undefined;
  close = vi.fn();
  constructor(public url: string) {
    super();
    Events.connections.push(this);
  }
  emit(type: string, data: unknown) {
    this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
}

function mount(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={queryClient}>
    <ConfigProvider button={{ autoInsertSpace: false }}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </MemoryRouter>
    </ConfigProvider>
  </QueryClientProvider>);
}

function fixture(actor = sales, configured = true) {
  Events.connections = [];
  vi.stubGlobal('EventSource', Events);
  const respond = (data: unknown, status = 200) => Response.json({ data }, { status });
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api/v1', '');
    if (path === '/auth/me') return respond(actor);
    if (path === '/ai/config') {
      return respond({ chat_configured: configured, embedding_configured: configured, knowledge_configured: configured });
    }
    if (path === '/customers/' + customerId) return respond({ id: customerId, name: '华星科技', version: 1 });
    if (path === '/customers/owner-options' || path === '/contacts') return respond(empty);
    if (path === '/agent/runs') return init?.method === 'POST' ? respond(pending, 202) : respond(empty);
    if (path === '/agent/runs/' + pending.id) return respond(pending);
    if (path === '/documents' && init?.method === 'POST') return respond(doc, 202);
    if (path === '/documents') return respond({ ...empty, items: [doc] });
    if (path === '/documents/' + doc.id) return respond(doc);
    if (path === '/ai/config/check') return respond({ chat: { ok: true }, embedding: { ok: true }, embedding_dimension: 2 });
    if (path === '/knowledge/search') return respond({ items: [] });
    throw new Error('Unexpected request ' + path);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function salesFixture(handler: (path: string, init?: RequestInit) => Response | undefined) {
  const base = fixture();
  const handle = vi.fn(async (input: string, options?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api/v1', '');
    return handler(path, options) ?? base(input, options);
  });
  vi.stubGlobal('fetch', handle);
  return handle;
}

function result(body: unknown, status = 200) {
  return Response.json({ data: body }, { status });
}

describe('Phase 4 sales workflow', () => {
  it('submits meeting notes, stops the stream for approval, and saves an edited email', async () => {
    const draft: SalesResult = {
      version: 1, profile: { id: customerId, name: '华星科技' }, crm_summary: [], knowledge_sources: {},
      knowledge_insufficient: false, meeting: { needs: ['本地部署'], budget: null }, followup: {},
      email_draft: { subject: '跟进', body: '感谢本次沟通。', recipients: [], attachments: [], confirmations: [] },
      approval_ids: ['approval-example'], approval_statuses: { 'approval-example': 'pending' },
    };
    const working: Run = { ...pending, intent: 'sales_followup' };
    let snapshot: Run = working;
    const fetchMock = salesFixture((path, init) => {
      if (path === '/customers') return result({ ...empty, items: [{ id: customerId, name: '华星科技' }] });
      if (path === '/opportunities') return result(empty);
      if (path.endsWith('/timeline')) return result({ items: [] });
      if (path === '/agent/runs' && init?.method === 'POST') return result(working, 202);
      if (path === '/agent/runs/' + working.id) return result(snapshot);
      if (path.endsWith('/draft')) {
        const update = JSON.parse(String(init?.body));
        expect(update).toEqual({ version: 1, email_draft: { subject: '人工确认的邮件', body: '感谢本次沟通。' } });
        const revised = { ...draft, version: 2, user_edited: true, email_draft: { ...draft.email_draft!, ...update.email_draft } };
        snapshot = { ...snapshot, result: { query: '销售跟进', sections: [], workflow: revised } };
        return result(snapshot);
      }
    });
    mount('/sales-followup?customer_id=' + customerId);
    fireEvent.change(await screen.findByLabelText('原始会议记录'), { target: { value: '客户需要本地部署，预算待确认。' } });
    fireEvent.click(screen.getByRole('button', { name: /^生成$/ }));
    await waitFor(() => expect(Events.connections).toHaveLength(1));
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/agent/runs', expect.objectContaining({
      method: 'POST', body: expect.stringContaining('客户需要本地部署，预算待确认。'),
    }));
    const stream = Events.connections[0];
    act(() => stream.emit('progress', { step: 'extract_meeting' }));
    expect(await screen.findByText('正在提取会议内容')).toBeVisible();
    snapshot = { ...working, status: 'awaiting_approval', result: { query: '销售跟进', sections: [], workflow: draft } };
    act(() => stream.emit('done', snapshot));
    expect(await screen.findByText('等待人工审批')).toBeVisible();
    expect(stream.close).toHaveBeenCalled();
    expect(await screen.findByText('本地部署')).toBeVisible();
    fireEvent.click(screen.getByRole('tab', { name: '邮件草稿' }));
    fireEvent.change(screen.getByLabelText('邮件主题'), { target: { value: '人工确认的邮件' } });
    fireEvent.click(screen.getByRole('button', { name: '保存邮件草稿' }));
    expect(await screen.findByText('已保存人工编辑')).toBeVisible();
  });

  it('shows field differences and the persisted execution failure after a version conflict', async () => {
    let approval: Approval = {
      id: 'demo-approval', run_id: 'demo-run', customer_id: customerId, customer_name: '华星科技',
      opportunity_title: '私有化部署', action_type: 'update_opportunity_stage', status: 'pending',
      version: 1, expected_resource_version: 3, payload_hash: '0'.repeat(64),
      before_values: { stage: 'needs_confirmed' }, proposed_payload: { stage: 'solution' },
      pending_payload: { stage: 'solution' }, proposal_reason: '客户同意进入方案沟通',
      evidence_refs: [{ kind: 'meeting_input', run_id: 'demo-run', quote: '已沟通方案。' }],
      expires_at: '2026-11-26T06:00:00Z', created_at: pending.created_at,
    };
    salesFixture((path, options) => {
      if (path === '/customers') return result(empty);
      if (path === '/approvals') return result({ ...empty, items: [approval] });
      if (path === '/approvals/demo-approval') return result(approval);
      if (path.endsWith('/approve')) {
        expect(JSON.parse(String(options?.body))).toEqual({ version: 1, payload_hash: '0'.repeat(64) });
        approval = { ...approval, version: 2, status: 'failed', execution_result: { message: '目标记录已更新' } };
        return Response.json({ error: { code: 'VERSION_CONFLICT' } }, { status: 409 });
      }
    });
    mount('/approvals?approval_id=demo-approval');
    expect(await screen.findByText('CRM 变更前')).toBeVisible();
    expect(screen.getByText('当前审批预览')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '批准并执行' }));
    expect(await screen.findByText('记录已由其他人更新。请重新加载后再提交。')).toBeVisible();
    expect(await screen.findByText('目标记录已更新')).toBeVisible();
    expect(screen.queryByRole('button', { name: '批准并执行' })).toBeNull();
  });
});

describe('Phase 3 interface', () => {
  it('starts from customer detail and displays validated real event shapes', async () => {
    const fetchMock = fixture();
    mount('/customers/' + customerId);
    fireEvent.click(await screen.findByRole('link', { name: 'AI 客户分析' }));
    await waitFor(() => expect(Events.connections).toHaveLength(1));
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/agent/runs', expect.objectContaining({
      method: 'POST', body: JSON.stringify({
        query: '分析客户目前的销售情况', intent: 'customer_analysis', customer_id: customerId,
      }),
    }));
    const connection = Events.connections[0];
    expect(connection.url).toBe('/api/v1/agent/runs/run-test/events');
    act(() => connection.emit('progress', { step: 'load_customer_context' }));
    expect(await screen.findByText('正在读取客户资料')).toBeVisible();
    act(() => connection.emit('agent', { agent_name: 'customer_insight', status: 'running' }));
    expect(await screen.findByText('客户洞察 · 执行中')).toBeVisible();
    act(() => connection.emit('agent', { agent_name: 'customer_insight', status: 'completed', evidence_count: 2 }));
    expect(await screen.findByText('客户洞察 · 已完成 · 2 条来源')).toBeVisible();
    const section = { category: '需求', kind: 'fact', text: '来自 CRM 的部署要求', citations: [] };
    act(() => connection.emit('section', { index: 0, section }));
    expect(await screen.findByText(section.text)).toBeVisible();
    act(() => connection.emit('done', {
      ...pending, status: 'completed', duration_ms: 120, result: { query: '分析客户', sections: [section] },
    }));
    expect(await screen.findByText('生成完成')).toBeVisible();
    expect(connection.close).toHaveBeenCalled();
  });

  it('displays model setup status and disables submission while chat is unconfigured', async () => {
    fixture(sales, false);
    mount('/workbench');
    expect(await screen.findByText('聊天模型尚未配置，请联系管理员。')).toBeVisible();
    fireEvent.change(screen.getByLabelText('销售问题'), { target: { value: '查询产品用途' } });
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled();
  });

  it('uploads a file with CSRF and shows the admin document detail', async () => {
    const fetchMock = fixture(admin);
    mount('/knowledge');
    const input = await screen.findByLabelText('选择知识文档');
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    expect(await screen.findByText('向量模型 通过 · 2 维')).toBeInTheDocument();
    const file = new File(['# Atlas'], 'atlas.md', { type: 'text/markdown' });
    fireEvent.change(input, { target: { files: [file] } });
    fireEvent.click(screen.getByRole('button', { name: '上传并处理' }));
    const drawer = await screen.findByRole('dialog', { name: 'atlas.md' });
    expect(within(drawer).getByText('文档 ID')).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/documents', expect.objectContaining({
      method: 'POST', headers: { 'X-CSRF-Token': 'csrf-fixture' }, body: expect.any(FormData),
    }));
  });

  it('allows sales to test retrieval with no management controls', async () => {
    const fetchMock = fixture();
    mount('/knowledge');
    const input = await screen.findByRole('textbox', { name: '知识检索问题' });
    expect(screen.queryByRole('button', { name: '上传并处理' })).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: '有本地部署资料吗？' } });
    fireEvent.click(screen.getByRole('button', { name: '检索' }));
    expect(await screen.findByText('没有找到符合阈值的可访问片段。')).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/knowledge/search', expect.objectContaining({ method: 'POST' }));
  });
});
