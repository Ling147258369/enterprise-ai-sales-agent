import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Form, Input, InputNumber, Select, Space, Typography } from 'antd';
import { Link, useSearchParams } from 'react-router-dom';
import { AgentProgressList } from '../components/AgentProgressList';
import { intentLabels, isActive, type Run, runLabels, stepLabels } from '../api/ai';
import { errorText, localTime } from '../api/client';
import { salesApi, type SalesIntent } from '../api/sales';
import { useRunEvents } from '../api/useRunEvents';
import { Failure } from '../components/Feedback';
import { CustomerSelect, RelatedSelect, RunBadge } from '../components/SalesFields';
import { SalesResults } from '../components/SalesResults';

const followupTypes: SalesIntent[] = ['sales_followup', 'meeting_summary', 'email_draft', 'action_proposal'];
const visitTypes: SalesIntent[] = ['visit_preparation'];
const emailTypes = {
  thanks: '拜访感谢', product_materials: '补充产品资料', technical: '技术方案跟进',
  pricing: '报价沟通', questions: '客户问题回复', meeting: '下一次会议邀约',
};
type Fields = {
  customer_id: string; opportunity_id?: string; query?: string; visit_date?: string;
  objective?: string; format?: string; duration_minutes?: number; attendees?: string; notes?: string;
  source: 'text' | 'activity'; activity_id?: string; meeting_content?: string; email_type?: string; intent: SalesIntent;
};

function WorkflowForm({ visit, customerId, activityId, opportunityId, initialMode, busy, submit }: {
  visit: boolean; customerId?: string; activityId?: string; opportunityId?: string; initialMode: SalesIntent; busy: boolean; submit: (input: unknown) => void;
}) {
  const [form] = Form.useForm<Fields>();
  const customer = Form.useWatch('customer_id', form);
  const source = Form.useWatch('source', form) ?? 'text';
  const intent = Form.useWatch('intent', form) ?? initialMode;
  function start(values: Fields) {
    const query = visit ? values.query?.trim() || values.objective?.trim() || '请准备客户拜访' : intentLabels[values.intent];
    submit({
      intent: visit ? 'visit_preparation' : values.intent, customer_id: values.customer_id,
      opportunity_id: values.opportunity_id || null, query,
      ...(visit ? { visit: {
        visit_date: values.visit_date || null, objective: values.objective?.trim() || null, format: values.format || null,
        duration_minutes: values.duration_minutes, attendees: (values.attendees ?? '').split(/[,，、\n]/)
          .map((item) => item.trim()).filter(Boolean), notes: values.notes?.trim() || null,
      } } : { followup: {
        email_type: values.email_type ?? 'thanks',
        ...(values.source === 'activity' ? { activity_id: values.activity_id } : { meeting_content: values.meeting_content }),
      } }),
    });
  }
  return <Form form={form} layout="vertical" onFinish={start} disabled={busy}
    initialValues={{ customer_id: customerId, opportunity_id: opportunityId, intent: initialMode, source: activityId ? 'activity' : 'text',
      activity_id: activityId, email_type: 'thanks' }}
    onValuesChange={(changed) => {
      if ('customer_id' in changed) form.setFieldsValue({ opportunity_id: undefined, activity_id: undefined });
    }}>
    <div className="sales-form-grid">
      <Form.Item name="customer_id" label="客户" rules={[{ required: true, message: '请选择客户' }]}>
        <CustomerSelect />
      </Form.Item>
      <Form.Item name="opportunity_id" label="关联商机">
        <RelatedSelect kind="opportunities" customer={customer} />
      </Form.Item>
    </div>
    {visit ? <>
      <Form.Item name="query" label="自然语言要求">
        <Input.TextArea aria-label="自然语言要求" rows={2} maxLength={1000}
          placeholder="例如，准备明天的客户拜访，重点介绍私有化部署方案" />
      </Form.Item>
      <Form.Item name="objective" label="拜访目标">
        <Input aria-label="拜访目标" maxLength={600} />
      </Form.Item>
      <div className="sales-form-grid">
        <Form.Item name="visit_date" label="拜访日期"><Input aria-label="拜访日期" type="date" /></Form.Item>
        <Form.Item name="format" label="拜访形式"><Select aria-label="拜访形式" allowClear options={[
          { value: 'onsite', label: '现场' }, { value: 'video', label: '视频' },
          { value: 'phone', label: '电话' }, { value: 'other', label: '其他' },
        ]} /></Form.Item>
        <Form.Item name="duration_minutes" label="预计时长（分钟）"><InputNumber aria-label="预计时长"
          min={5} max={480} precision={0} style={{ width: '100%' }} /></Form.Item>
        <Form.Item name="attendees" label="参会人员"><Input aria-label="参会人员" placeholder="用逗号分隔" maxLength={600} /></Form.Item>
      </div>
      <Form.Item name="notes" label="补充说明"><Input.TextArea aria-label="补充说明" rows={2} maxLength={600} /></Form.Item>
    </> : <>
      <div className="sales-form-grid">
        <Form.Item name="intent" label="生成内容">
          <Select aria-label="生成内容" options={followupTypes.map((value) => ({ value, label: intentLabels[value] }))} />
        </Form.Item>
        <Form.Item name="source" label="纪要来源">
          <Select aria-label="纪要来源" options={[{ value: 'text', label: '粘贴会议或拜访笔记' },
            { value: 'activity', label: '已有 CRM 沟通记录' }]} />
        </Form.Item>
      </div>
      {source === 'activity' ? <Form.Item name="activity_id" label="沟通记录"
        rules={[{ required: true, message: '请选择沟通记录' }]}>
        <RelatedSelect kind="activities" customer={customer} />
      </Form.Item> : <Form.Item name="meeting_content" label="原始会议记录"
        rules={[{ required: true, whitespace: true, message: '请输入会议记录' }]}>
        <Input.TextArea aria-label="原始会议记录" rows={6} maxLength={6000} showCount />
      </Form.Item>}
      {(intent === 'sales_followup' || intent === 'email_draft') && <Form.Item name="email_type" label="邮件用途">
        <Select aria-label="邮件用途" options={Object.entries(emailTypes).map(([value, label]) => ({ value, label }))} />
      </Form.Item>}
    </>}
    <Button type="primary" htmlType="submit" loading={busy}>{visit ? '生成拜访方案' : '生成'}</Button>
  </Form>;
}

const eventStatuses: Record<string, string> = {
  pending: '等待处理', running: '运行中', awaiting_customer: '等待选择客户', awaiting_approval: '等待人工审批',
  approved: '已批准', executing: '正在执行', executed: '执行成功', failed: '执行失败', completed: '已完成',
  rejected: '已拒绝', cancelled: '已取消', expired: '已过期',
};

export function SalesWorkflow({ visit }: { visit: boolean }) {
  const [params, setParams] = useSearchParams();
  const queryClient = useQueryClient();
  const selectedId = params.get('run_id') ?? '';
  const customer = params.get('customer_id') ?? '';
  const activity = visit ? undefined : params.get('activity_id') ?? undefined;
  const opportunity = params.get('opportunity_id') ?? undefined;
  const mode = params.get('mode') as SalesIntent;
  const initialMode = visit ? 'visit_preparation' : followupTypes.includes(mode) ? mode : 'sales_followup';
  const [live, setLive] = useState<Run | null>(null);
  const [connection, setConnection] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [after, setAfter] = useState('');
  const runQuery = useQuery({
    queryKey: ['ai', 'sales-run', selectedId], queryFn: () => salesApi.run(selectedId), enabled: !!selectedId,
  });
  const run = live?.id === selectedId && (isActive(live) || isActive(runQuery.data) || !runQuery.data)
    ? live : runQuery.data;
  const history = useQuery({
    queryKey: ['ai', 'sales-history', visit, customer, after],
    queryFn: () => salesApi.history(customer, after, visit ? visitTypes : followupTypes),
  });
  const timeline = useQuery({
    queryKey: ['ai', 'sales-timeline', selectedId], queryFn: () => salesApi.timeline(selectedId),
    enabled: !!run && !isActive(run),
  });
  useEffect(() => {
    if (runQuery.data?.id === selectedId && isActive(runQuery.data)) {
      const snapshot = runQuery.data;
      setLive((current) => current?.id === selectedId ? current : snapshot);
    }
  }, [runQuery.data, selectedId]);
  useRunEvents(run?.id, isActive(run), attempt, setLive, () => {
    void queryClient.invalidateQueries({ queryKey: ['ai', 'sales-run', selectedId] });
    void queryClient.invalidateQueries({ queryKey: ['ai', 'sales-history'] });
    void queryClient.invalidateQueries({ queryKey: ['ai', 'sales-timeline', selectedId] });
  }, setConnection);
  function open(id: string) {
    setConnection('');
    setParams((current) => { current.set('run_id', id); return current; });
  }
  function accept(next: Run) {
    setLive(next);
    queryClient.setQueryData(['ai', 'sales-run', next.id], next);
    open(next.id);
  }
  const mutate = useMutation({
    mutationFn: (operation: () => Promise<Run>) => operation(),
    onSuccess: accept,
  });
  const workflow = run?.result?.workflow;
  return <>
    <div className="page-heading">
      <div>
        {customer && <Link to={'/customers/' + customer}>返回客户详情</Link>}
        <Typography.Title level={2}>{visit ? 'AI 销售拜访准备' : 'AI 销售跟进'}</Typography.Title>
      </div>
      <Link to="/workbench">AI 销售工作台</Link>
    </div>
    <div className="sales-workflow-grid">
      <div className="ai-stack">
        <Card title={visit ? '拜访信息' : '会议与跟进'} size="small">
          <WorkflowForm key={initialMode + customer + (activity ?? '') + (opportunity ?? '')} visit={visit} initialMode={initialMode}
            customerId={customer || undefined} activityId={activity} opportunityId={opportunity}
            busy={mutate.isPending || isActive(run)}
            submit={(input) => mutate.mutate(() => salesApi.start(input))} />
        </Card>
        {mutate.error && <Alert type="error" showIcon message={errorText(mutate.error)} />}
        {runQuery.error && <Failure error={runQuery.error} retry={() => void runQuery.refetch()} />}
        {connection && <Alert type="warning" showIcon message={connection} action={<Button size="small"
          onClick={() => { setAttempt((previous) => previous + 1); void runQuery.refetch(); }}>重新连接</Button>} />}
        {run && <Card title={run.intent ? intentLabels[run.intent] : '执行结果'} size="small" extra={<RunBadge run={run} />}>
          <AgentProgressList agents={run.agents} />
          {run.error_message && <Alert type="error" showIcon message={run.error_message} />}
          {run.result_unavailable && <Alert type="warning" showIcon message={run.result_unavailable} />}
          {run.status === 'awaiting_customer' && <Space wrap>
            {run.result?.candidates?.map((item) => <Button key={item.id} loading={mutate.isPending}
              onClick={() => mutate.mutate(() => salesApi.select(run.id, item.id))}>
              {[item.name, item.industry, item.id.slice(0, 8)].filter(Boolean).join(' · ')}
            </Button>)}
          </Space>}
          {workflow && <SalesResults key={run.id} workflow={workflow} runId={run.id} busy={mutate.isPending}
            targetVisitId={visit ? params.get('activity_id') ?? undefined : undefined}
            save={(patch) => mutate.mutate(() => salesApi.save(run.id, { version: workflow.version, ...patch }))}
            regenerate={(email) => mutate.mutate(() => salesApi.regenerate(run.id, email))} />}
          {!!timeline.data?.items.length && <details className="sales-actions"><summary>执行时间线</summary>
            <ol className="sales-list">{timeline.data.items.filter((item) => item.event !== 'node' && item.event !== 'agent').map((item) =>
              <li key={item.id}>{stepLabels[item.data.step] ?? eventStatuses[item.data.status] ?? item.event}
                {item.at && ' · ' + localTime(item.at)}</li>)}</ol>
          </details>}
        </Card>}
      </div>
      <Card size="small" title="历史记录" loading={history.isPending}>
        {history.error && <Failure error={history.error} retry={() => void history.refetch()} />}
        <Space direction="vertical" className="ai-stack">
          {!history.data?.items.length && <Typography.Text type="secondary">暂无记录</Typography.Text>}
          {history.data?.items.map((item) => <Button block key={item.id} onClick={() => open(item.id)}
            type={selectedId === item.id ? 'primary' : 'default'}>
            {localTime(item.created_at)} · {runLabels[item.status]}
          </Button>)}
          {after && <Button onClick={() => setAfter('')}>返回最新</Button>}
          {history.data?.next_cursor && <Button onClick={() => setAfter(history.data?.next_cursor ?? '')}>更早记录</Button>}
        </Space>
      </Card>
    </div>
  </>;
}
