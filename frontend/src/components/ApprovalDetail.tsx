import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Descriptions, Divider, Form, Input, Select, Space, Table, Timeline, Typography } from 'antd';
import { Link } from 'react-router-dom';
import type { Citation } from '../api/ai';
import { localTime, stages } from '../api/client';
import { actionLabels, type Approval, type Parameters, priorityLabels, salesApi } from '../api/sales';
import { ApprovalBadge } from './SalesFields';
import { CitationButton, SourceDrawer } from './SourceDrawer';
import { Failure } from './Feedback';

const labels: Record<string, string> = {
  title: '任务标题', description: '任务说明', assignee_id: '负责人', due_at: '截止时间',
  priority: '优先级', stage: '商机阶段', reason: '变更原因', notes: '商机备注',
  type: '沟通类型', content: '沟通内容', occurred_at: '发生时间',
};
const kinds: Record<string, string> = { meeting: '会议', call: '电话', email: '邮件', note: '记录' };
const auditLabels: Record<string, string> = {
  proposed: '生成建议', edited: '修改建议', approved: '人工批准', rejected: '人工拒绝',
  cancelled: '取消审批', expired: '审批过期', executed: '执行成功', execution_failed: '执行失败',
  created: '创建 CRM 记录', updated: '更新 CRM 记录', stage_changed: '更新 CRM 商机阶段',
};
const links: Record<string, string> = { tasks: '/tasks', opportunities: '/opportunities', activities: '/customers/' };

function localInput(value: string | null) {
  return value ? new Date(Date.parse(value) + 8 * 60 * 60 * 1000).toISOString().slice(0, 19) : '';
}

export function ApprovalDetail({ approval, busy, save, decide }: {
  approval: Approval; busy: boolean; save: (params: Parameters) => void;
  decide: (action: 'approve' | 'reject' | 'cancel', reason?: string) => void;
}) {
  const [draft, setDraft] = useState<Parameters>({});
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');
  const [source, setSource] = useState<Citation | null>(null);
  const pending = approval.status === 'pending';
  const assignees = useQuery({
    queryKey: ['crm', 'approval-assignees', approval.customer_id],
    queryFn: () => salesApi.assignable(approval.customer_id),
    enabled: approval.action_type === 'create_followup_task',
  });
  const options = (assignees.data?.items ?? []).map((item) => ({ value: item.id, label: String(item.display_name) }));
  const fields = Object.keys(labels).filter((field) => field in approval.pending_payload);
  const changed = Object.entries(draft).some(([key, value]) => value !== approval.pending_payload[key]);
  const selected = { ...approval.pending_payload, ...draft };
  const incomplete = approval.action_type === 'create_followup_task' ? !selected.assignee_id || !selected.due_at
    : approval.action_type === 'create_activity' && !selected.occurred_at;

  function display(field: string, value?: string | null) {
    if (!value) return '—';
    if (field === 'assignee_id') return options.find((item) => item.value === value)?.label ?? value;
    if (field.endsWith('_at')) return localTime(value);
    return ({ stage: stages, type: kinds, priority: priorityLabels }[field]?.[value]) ?? value;
  }
  function edit(field: string, value: string | null) {
    setDraft((previous) => ({ ...previous, [field]: value }));
  }
  function input(field: string) {
    const value = selected[field];
    const choices = { type: kinds, stage: stages, priority: priorityLabels }[field];
    if (choices || field === 'assignee_id') return <Select value={value ?? undefined} aria-label={labels[field]}
      allowClear={field === 'assignee_id'} loading={field === 'assignee_id' && assignees.isFetching}
      options={choices ? Object.entries(choices).map(([value, label]) => ({ value, label })) : options}
      onChange={(value) => edit(field, value ?? null)} />;
    if (field.endsWith('_at')) return <Input aria-label={labels[field]} type="datetime-local" step={1}
      value={localInput(value)} onChange={(event) => {
        const date = event.target.value;
        edit(field, date ? date + (date.length === 16 ? ':00' : '') + '+08:00' : null);
      }} />;
    if (['description', 'notes', 'content', 'reason'].includes(field)) return <Input.TextArea
      aria-label={labels[field]} value={value ?? ''} autoSize={{ minRows: 2, maxRows: 7 }}
      onChange={(event) => edit(field, event.target.value || null)} />;
    return <Input aria-label={labels[field]} value={value ?? ''}
      onChange={(event) => edit(field, event.target.value || null)} />;
  }
  const record = approval.execution_result;
  const destination = record?.entity ? links[record.entity] : undefined;
  return <div className="ai-stack">
    <Space wrap><Typography.Title level={4}>{actionLabels[approval.action_type]}</Typography.Title>
      <ApprovalBadge status={approval.status} /></Space>
    <Descriptions column={1} items={[
      { key: 'customer', label: '客户', children: <Link to={'/customers/' + approval.customer_id}>{approval.customer_name}</Link> },
      { key: 'opportunity', label: '商机', children: approval.opportunity_title || '—' },
      { key: 'version', label: '目标记录版本', children: approval.expected_resource_version },
      { key: 'expiry', label: '审批有效期至', children: localTime(approval.expires_at) },
      { key: 'reason', label: 'AI 建议原因', children: approval.proposal_reason },
    ]} />
    {approval.evidence_refs.map((item, index) => <div key={index} className="ai-source-summary">
      <blockquote className="ai-prewrap">{item.quote}</blockquote>
      {item.kind === 'crm' ? <CitationButton source={item} open={setSource} />
        : <Link to={'/sales-followup?run_id=' + approval.run_id}>查看原始会议记录</Link>}
    </div>)}
    <Table size="small" rowKey="field" pagination={false} scroll={{ x: 500 }}
      dataSource={fields.map((field) => ({ field }))} columns={[
        { title: '字段', dataIndex: 'field', render: (field: string) => labels[field] },
        { title: 'CRM 变更前', render: (_, row) => <span className="ai-prewrap">{display(row.field, approval.before_values[row.field])}</span> },
        { title: '原始 AI 建议', render: (_, row) => <span className="ai-prewrap">{display(row.field, approval.proposed_payload[row.field])}</span> },
        { title: approval.approved_payload ? '最终批准内容' : '当前审批预览',
          render: (_, row) => <span className="ai-prewrap">{display(row.field, (approval.approved_payload ?? approval.pending_payload)[row.field])}</span> },
      ]} />
    {approval.status === 'approved' && <Button type="primary" loading={busy}
      onClick={() => decide('approve')}>重试 CRM 写入</Button>}
    {pending && <>
      <Form layout="vertical" disabled={busy} onFinish={() => save(Object.fromEntries(fields.map((field) => [field, selected[field]])))}>
        <div className="sales-form-grid">{fields.map((field) => <Form.Item key={field}
          label={labels[field] + (field.endsWith('_at') ? '（北京时间）' : '')}>{input(field)}</Form.Item>)}</div>
        {assignees.error && <Failure error={assignees.error} retry={() => void assignees.refetch()} />}
        {incomplete && <Alert type="info" showIcon message={approval.action_type === 'create_activity'
          ? '请确认沟通发生时间。' : '请确认任务负责人和截止时间。'} />}
        <Space wrap className="sales-actions">
          <Button htmlType="submit" disabled={!changed} loading={busy}>保存修改并刷新预览</Button>
          <Button type="primary" disabled={changed || incomplete} loading={busy}
            onClick={() => decide('approve')}>批准并执行</Button>
          <Button onClick={() => setRejecting(!rejecting)}>拒绝</Button>
          <Button onClick={() => decide('cancel')}>取消审批</Button>
        </Space>
      </Form>
      {rejecting && <Form layout="vertical" onFinish={() => decide('reject', reason.trim())}>
        <Form.Item label="拒绝原因"><Input.TextArea aria-label="拒绝原因" value={reason} maxLength={1000}
          onChange={(event) => setReason(event.target.value)} /></Form.Item>
        <Button danger htmlType="submit" disabled={!reason.trim()} loading={busy}>确认拒绝</Button>
      </Form>}
    </>}
    {approval.rejection_reason && <Alert type="info" message={'拒绝原因 · ' + approval.rejection_reason} />}
    {record?.message && <Alert type="error" showIcon message={record.message} />}
    {record?.id && <Alert type="success" showIcon message={'已写入 CRM · ' + record.id}
      action={destination && <Link to={record.entity === 'activities' ? destination + approval.customer_id : destination}>查看 CRM</Link>} />}
    {!!approval.audit?.length && <>
      <Divider orientation="left">审计记录</Divider>
      <Timeline items={approval.audit.map((item) => ({
        color: item.outcome === 'failure' ? 'red' : undefined,
        children: (auditLabels[item.action] ?? item.action) + ' · ' + localTime(item.created_at),
      }))} />
    </>}
    <SourceDrawer source={source} close={() => setSource(null)} />
  </div>;
}
