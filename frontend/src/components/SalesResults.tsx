import { useState } from 'react';
import { Alert, Button, Card, Descriptions, Form, Input, Space, Tabs, Tag, Typography } from 'antd';
import { Link } from 'react-router-dom';
import type { Citation } from '../api/ai';
import { localTime } from '../api/client';
import { priorityLabels, type EmailDraft, type SalesResult, type VisitPlan } from '../api/sales';
import { CitationButton, SourceDrawer } from './SourceDrawer';
import { ApprovalBadge } from './SalesFields';

const meetingFields: Record<string, string> = {
  topic: '主题', meeting_time: '会议时间', attendees: '参会人员', needs: '客户需求', concerns: '客户关注',
  technical_requirements: '技术要求', budget: '预算', purchasing_timeline: '采购时间', decision_process: '决策流程',
  confirmed: '已确认', open_questions: '待确认', objections: '客户异议', risks: '风险', commitments: '双方承诺',
  next_actions: '行动事项', inferences: 'AI 推断',
};
const followupFields: Record<string, string> = {
  priority: '优先级', recommended_timing: '建议跟进时间', channel: '跟进方式',
  discussion_points: '下次沟通重点', materials: '准备资料', open_questions: '待解决问题', opportunity_risks: '商机风险',
};
const channels: Record<string, string> = { email: '邮件', phone: '电话', meeting: '会议', other: '其他' };
const visitFormats: Record<string, string> = { onsite: '现场', video: '视频', phone: '电话', other: '其他' };
const planFields = {
  primary_objective: '核心目标', secondary_objectives: '次要目标', confirmation_points: '建议确认',
  expected_outcome: '预期成果', questions: '建议提问', risks: '风险提示', next_steps: '下一步建议', unknowns: '待确认',
} as const;

function TextValue({ value }: { value: string | string[] | null | undefined }) {
  if (Array.isArray(value) && value.length) return <ul className="sales-list">{value.map((text, index) =>
    <li key={index} className="ai-prewrap">{text}</li>)}</ul>;
  return typeof value === 'string' && value ? <span className="ai-prewrap">{value}</span>
    : <Typography.Text type="secondary">待确认</Typography.Text>;
}

function EmailEditor({ draft, busy, onSave, regenerate }: {
  draft: EmailDraft; busy: boolean; onSave: (data: Pick<EmailDraft, 'subject' | 'body'>) => void;
  regenerate: () => void;
}) {
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  return <Form layout="vertical" onFinish={() => onSave({ subject: subject.trim(), body: body.trim() })}>
    <Form.Item label="邮件主题"><Input aria-label="邮件主题" value={subject} maxLength={200}
      onChange={(event) => setSubject(event.target.value)} /></Form.Item>
    <Form.Item label="建议收件人"><TextValue value={draft.recipients.map((item) =>
      item.email ? item.name + ' <' + item.email + '>' : item.name)} /></Form.Item>
    <Form.Item label="邮件正文"><Input.TextArea aria-label="邮件正文" value={body} rows={8} maxLength={8000}
      onChange={(event) => setBody(event.target.value)} /></Form.Item>
    <Descriptions column={1} items={[
      { key: 'attachments', label: '建议附件', children: <TextValue value={draft.attachments} /> },
      { key: 'confirmations', label: '发送前确认', children: <TextValue value={draft.confirmations} /> },
    ]} />
    <Space wrap className="sales-actions">
      <Button type="primary" htmlType="submit" loading={busy} disabled={!subject.trim() || !body.trim()}>保存邮件草稿</Button>
      <Typography.Text copyable={{ text: subject + '\n\n' + body }}>复制邮件</Typography.Text>
      <Button disabled={busy} onClick={regenerate}>重新生成邮件</Button>
    </Space>
  </Form>;
}

type PlanField = keyof typeof planFields;
function VisitEditor({ plan, workflow, onSave, busy, open, targetVisitId }: {
  plan: VisitPlan; workflow: SalesResult; onSave: (plan: VisitPlan) => void; busy: boolean;
  open: (source: Citation) => void;
  targetVisitId?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(plan);
  const keys = Object.keys(planFields) as PlanField[];
  const text = [
    workflow.profile.name, ...keys.map((key) => planFields[key] + '\n' + [plan[key]].flat().join('\n')),
    '拜访议程\n' + plan.agenda.map((item) => item.topic + ' ' + item.discussion).join('\n'),
    ...plan.products.map((item) => item.quote + '\n' + item.rationale),
  ].join('\n\n');
  const request = workflow.visit_request;
  const contacts = workflow.crm_summary.filter((item) => item.entity === 'contacts');
  const visitPlan = [
    '核心目标：' + plan.primary_objective,
    '拜访议程\n' + plan.agenda.map((item) => item.topic + ' · ' + item.discussion).join('\n'),
    '预期成果：' + plan.expected_outcome,
  ].join('\n\n');
  return <div className="ai-stack">
    <Link to={targetVisitId ? '/sales/activities?focus=' + encodeURIComponent(targetVisitId) + '&apply_plan=1'
      : '/customers/' + workflow.profile.id + '?activity=create-visit'}
      state={{ visitPlan, customerId: workflow.profile.id }}>
      {targetVisitId ? '确认并应用到这次拜访' : '用此方案创建 CRM 拜访'}
    </Link>
    <Descriptions column={{ xs: 1, sm: 2 }} items={[
      { key: 'customer', label: '客户', children: workflow.profile.name },
      { key: 'industry', label: '行业', children: workflow.profile.industry || '待确认' },
      { key: 'owner', label: 'CRM 负责人', children: workflow.profile.owner || '待确认' },
      { key: 'time', label: '最近沟通', children: localTime(workflow.profile.latest_activity_at) },
      { key: 'summary', label: '业务背景', children: workflow.profile.summary || '待确认', span: 2 },
      { key: 'visit-date', label: '拜访日期', children: request?.visit_date || '待确认' },
      { key: 'visit-type', label: '拜访形式', children: visitFormats[request?.format ?? ''] || '待确认' },
      { key: 'duration', label: '预计时长', children: request?.duration_minutes ? request.duration_minutes + ' 分钟' : '待确认' },
      { key: 'attendees', label: '已输入参会人员', children: request?.attendees?.join('、') || '待确认' },
    ]} />
    <Card title="历史沟通与联系人" size="small">
      {!!contacts.length && <Space wrap>{contacts.map((item) => <Button size="small" key={item.id}
        onClick={() => open(item)}>{item.text?.split('\n')[0] ?? item.title}</Button>)}</Space>}
      {plan.history_facts?.map((fact, index) => {
        const record = workflow.crm_summary.find((item) => item.source_id === fact.source_id);
        return <div key={index} className="ai-source-summary"><Tag>CRM 原文</Tag>
          <p className="ai-prewrap">{fact.quote}</p>
          {record && !record.stale && <CitationButton source={record} open={open} />}
        </div>;
      })}
      {!plan.history_facts?.length && <p>可在来源页查看 CRM 沟通记录。</p>}
    </Card>
    {editing ? <Form layout="vertical" onFinish={() => {
      const fields = Object.fromEntries(keys.map((key) => {
        const field = draft[key];
        return [key, Array.isArray(field) ? field.map((value) => value.trim()).filter(Boolean) : field.trim()];
      }));
      onSave({ ...draft, ...fields });
    }}>
      {keys.map((key) => <Form.Item key={key} label={planFields[key]}>
        <Input.TextArea value={Array.isArray(draft[key]) ? draft[key].join('\n') : draft[key]}
          aria-label={planFields[key]} autoSize={{ minRows: 1, maxRows: 7 }}
          onChange={(event) => {
            const input = event.target.value;
            setDraft((value) => ({ ...value, [key]: Array.isArray(value[key]) ? input.split('\n') : input }));
          }} />
      </Form.Item>)}
      {draft.agenda.map((item, index) => <Form.Item key={index} label={'议程 ' + (index + 1)}>
        <Space direction="vertical" className="ai-stack">
          {(['topic', 'discussion'] as const).map((field) => <Input key={field} value={item[field]} maxLength={300}
            aria-label={field === 'topic' ? '议程主题' : '讨论事项'} onChange={(event) => {
              const value = event.target.value;
              setDraft((current) => ({ ...current, agenda: current.agenda.map((row, rowIndex) =>
                rowIndex === index ? { ...row, [field]: value } : row) }));
            }} />)}
        </Space>
      </Form.Item>)}
      <Space>
        <Button type="primary" htmlType="submit" loading={busy}>保存拜访草稿</Button>
        <Button onClick={() => setEditing(false)}>取消编辑</Button>
      </Space>
    </Form> : <>
      <Descriptions column={1} items={keys.map((key) => ({
        key, label: planFields[key], children: <TextValue value={plan[key]} />,
      }))} />
      <Card title="拜访议程" size="small"><ol className="sales-list">{plan.agenda.map((item, index) =>
        <li key={index}><strong>{item.topic}</strong> {item.discussion}</li>)}</ol></Card>
      <Space wrap>
        <Button onClick={() => { setDraft(plan); setEditing(true); }}>编辑拜访方案</Button>
        <Typography.Text copyable={{ text }}>复制拜访方案</Typography.Text>
      </Space>
    </>}
    <Card title="产品匹配" size="small">
      {!plan.products.length && <Typography.Text type="secondary">现有资料不足以确认产品匹配。</Typography.Text>}
      {plan.products.map((item, index) => <div className="ai-source-summary" key={index}>
        <Tag>知识原文</Tag><p>{item.quote}</p>
        {workflow.knowledge_sources[item.source_id] && <CitationButton
          source={workflow.knowledge_sources[item.source_id]} open={open} />}
        <p><Tag>AI 推断</Tag>{item.need} · {item.rationale}</p>
        <p><Tag>待确认</Tag>{item.conditions}</p>
      </div>)}
    </Card>
  </div>;
}

export function SalesResults({ workflow, runId, busy, save, regenerate, targetVisitId }: {
  workflow: SalesResult; runId: string; busy: boolean;
  save: (patch: { visit_plan: VisitPlan } | { email_draft: Pick<EmailDraft, 'subject' | 'body'> }) => void;
  regenerate: (email: boolean) => void;
  targetVisitId?: string;
}) {
  const [source, setSource] = useState<Citation | null>(null);
  const tabs = [];
  if (workflow.visit_plan) tabs.push({
    key: 'visit', label: '拜访方案',
    children: <VisitEditor key={workflow.version} plan={workflow.visit_plan} workflow={workflow}
      busy={busy} onSave={(plan) => save({ visit_plan: plan })} open={setSource} targetVisitId={targetVisitId} />,
  });
  if (workflow.meeting) tabs.push({
    key: 'meeting', label: '会议纪要', children: <>
      <Descriptions column={1} items={Object.entries(meetingFields).map(([key, label]) => ({
        key, label, children: <TextValue value={workflow.meeting?.[key]} />,
      }))} />
      {workflow.meeting_content && <details><summary>查看原始会议记录</summary>
        <p className="ai-prewrap">{workflow.meeting_content}</p></details>}
    </>,
  });
  if (Object.keys(workflow.followup).length) tabs.push({
    key: 'followup', label: '跟进建议', children: <Descriptions column={1}
      items={Object.entries(followupFields).map(([key, label]) => {
        const field = workflow.followup[key];
        const value = key === 'priority' ? priorityLabels[String(field)] : key === 'channel' ? channels[String(field)] : field;
        return { key, label, children: <TextValue value={value} /> };
      })} />,
  });
  if (workflow.email_draft) tabs.push({
    key: 'email', label: '邮件草稿',
    children: <EmailEditor key={workflow.version} draft={workflow.email_draft} busy={busy}
      onSave={(draft) => save({ email_draft: draft })} regenerate={() => regenerate(true)} />,
  });
  if (workflow.approval_ids.length) tabs.push({
    key: 'approvals', label: '行动建议', children: <div className="ai-stack">
      <Link to={'/approvals?run_id=' + runId}>在审批中心查看行动、确认参数并审批</Link>
      {workflow.approval_ids.map((id, index) => <Space key={id} wrap>
        <Link to={'/approvals?run_id=' + runId + '&approval_id=' + id}>查看建议 {index + 1}</Link>
        <ApprovalBadge status={workflow.approval_statuses[id] ?? 'pending'} />
      </Space>)}
    </div>,
  });
  tabs.push({
    key: 'sources', label: 'CRM 与知识来源', children: <>
      {workflow.crm_summary.map((item) => <div key={item.id} className="ai-source-summary">
        <Space>{item.stale ? <Tag>历史快照</Tag> : <CitationButton source={item} open={setSource} />}</Space>
        <p className="ai-prewrap">{item.text}</p>
      </div>)}
      <Space wrap>{Object.values(workflow.knowledge_sources).map((item) =>
        <CitationButton key={item.chunk_id} source={item} open={setSource} />)}</Space>
    </>,
  });
  return <div className="ai-stack">
    {workflow.knowledge_insufficient && <Alert type="info" showIcon message="当前可访问的产品资料不足。" />}
    {workflow.user_edited && <Tag>已保存人工编辑</Tag>}
    <Tabs items={tabs} />
    {workflow.visit_plan && <Button disabled={busy} onClick={() => regenerate(false)}>重新生成拜访方案</Button>}
    <SourceDrawer source={source} close={() => setSource(null)} />
  </div>;
}
