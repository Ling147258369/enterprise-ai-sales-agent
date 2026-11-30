import { AgentProgressList } from '../components/AgentProgressList';
import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Dropdown, Empty, Input, Modal, Select, Segmented, Space, Tag, Typography } from 'antd';
import { EllipsisOutlined } from '@ant-design/icons';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { api, errorText, localTime, User } from '../api/client';
import {
  Citation, Document, Intent, intentLabels, isActive, ModelConfig, Page, Run, runLabels, stepLabels,
} from '../api/ai';
import { CitationButton, SourceDrawer } from '../components/SourceDrawer';
import { Failure } from '../components/Feedback';
import { useRunEvents } from '../api/useRunEvents';
import { activityTypes } from './entityConfig';

const commands: { label: string; intent: Intent; query: string }[] = [
  { label: '分析客户', intent: 'customer_analysis', query: '分析客户目前的销售情况' },
  { label: '查询产品知识', intent: 'knowledge_qa', query: '公司目前有哪些产品？' },
  { label: '分析客户需求', intent: 'customer_analysis', query: '整理客户已明确和待确认的需求' },
  { label: '查询商机情况', intent: 'customer_analysis', query: '整理客户当前的商机情况和风险' },
  { label: '分析客户与产品匹配度', intent: 'combined_query', query: '哪些产品能够满足客户当前的需求？' },
];
const kindLabels = { fact: '事实依据', inference: 'AI 推断', recommendation: '建议', gap: '待确认' };
const customerGroups: Record<string, string> = { contacts: '联系人', opportunities: '商机', activities: '沟通记录', tasks: '跟进任务' };

function sourceKey(source: Citation) {
  return source.kind === 'knowledge' ? source.chunk_id : source.id;
}

export function SalesWorkbench({ actor, embedded = false, contextCustomerId, businessEntity, contextDocumentId, onNavigate }: {
  actor: User; embedded?: boolean; contextCustomerId?: string; businessEntity?: { kind: string; id: string };
  contextDocumentId?: string; onNavigate?: () => void;
}) {
  const [params, setParams] = useSearchParams();
  const { pathname } = useLocation();
  const modern = actor.role === 'sales' && (embedded || pathname.startsWith('/sales/'));
  const focus = params.get('focus_mode');
  const personalFocus = modern && !embedded && focus && ['today', 'yesterday', 'performance'].includes(focus) ? focus : undefined;
  const entityKind = businessEntity?.kind ?? (!embedded ? params.get('entity') : null);
  const entityId = businessEntity?.id ?? (!embedded ? params.get('entity_id') : null);
  const documentId = modern ? contextDocumentId ?? (!embedded ? params.get('document_id') : null) : null;
  const document = useQuery({
    queryKey: ['ai', 'document', documentId],
    queryFn: () => api<Document>('/documents/' + encodeURIComponent(documentId!)),
    enabled: Boolean(documentId),
  });
  const entity = useQuery({
    queryKey: ['crm', 'sales-context', actor.id, entityKind, entityId],
    queryFn: () => api<{ customer_id: string; customer_name: string; kind: string; label: string }>('/sales/context/'
      + encodeURIComponent(entityKind!) + '/' + encodeURIComponent(entityId!)),
    enabled: actor.role === 'sales' && Boolean(entityKind && entityId),
  });
  const customerId = actor.role === 'admin' ? null : entityKind && entityId ? entity.isError ? null : entity.data?.customer_id ?? null
    : embedded ? contextCustomerId ?? null : params.get('customer_id');
  const launch = !embedded && params.get('start') === '1';
  const client = useQueryClient();
  const [run, setRun] = useState<Run | null>(null);
  const [question, setQuestion] = useState(() => modern ? (params.get('question') ?? '').slice(0, 1000) : '');
  const [intent, setIntent] = useState<Intent | undefined>(personalFocus ? 'customer_analysis'
    : actor.role === 'admin' || documentId || modern && params.get('mode') === 'knowledge' ? 'knowledge_qa' : undefined);
  const [historySearch, setHistorySearch] = useState('');
  const [historyMode, setHistoryMode] = useState('active');
  const [removeConversation, setRemoveConversation] = useState<string>();
  const [historyBusy, setHistoryBusy] = useState(false);
  const [conversation, setConversation] = useState<string>();
  const [after, setAfter] = useState<string>();
  const [source, setSource] = useState<Citation | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [connection, setConnection] = useState('');
  const [streamAttempt, setStreamAttempt] = useState(0);
  const launched = useRef(false);
  const config = useQuery({ queryKey: ['ai', 'config'], queryFn: () => api<ModelConfig>('/ai/config') });
  const historyPath = '/agent/runs?' + new URLSearchParams({
    ...(customerId ? { customer_id: customerId } : {}),
    ...(after ? { after } : {}),
    ...(historyMode === 'archived' ? { history: historyMode } : {}),
  }).toString();
  const history = useQuery({
    queryKey: ['ai', 'runs', actor.id, customerId, after, historyMode],
    queryFn: () => api<Page<Run>>(historyPath),
  });
  const conversationRuns = useQuery({
    queryKey: ['ai', 'conversation', actor.id, conversation, customerId, historyMode],
    queryFn: () => api<Page<Run>>('/agent/runs?' + new URLSearchParams({
      conversation_id: conversation ?? '', ...(customerId ? { customer_id: customerId } : {}),
      ...(historyMode === 'archived' ? { history: historyMode } : {}),
    }).toString()),
    enabled: Boolean(conversation),
  });

  function refresh() {
    void client.invalidateQueries({ queryKey: ['ai', 'runs'] });
    void client.invalidateQueries({ queryKey: ['ai', 'conversation'] });
  }

  useRunEvents(run?.id, isActive(run), streamAttempt, setRun, refresh, setConnection);

  async function submit(query: string, selectedIntent = intent) {
    if (!query.trim() || sending || isActive(run) || (entityKind && entityId && !entity.isSuccess)
      || (selectedIntent === 'knowledge_qa' && documentId && !document.isSuccess)) return;
    setError('');
    setConnection('');
    setSending(true);
    try {
      const next = await api<Run>('/agent/runs', 'POST', {
        query, intent: selectedIntent, conversation_id: conversation,
        customer_id: selectedIntent === 'knowledge_qa' ? undefined : customerId ?? undefined,
        ...(entity.data && selectedIntent !== 'knowledge_qa' ? { context_kind: entityKind, context_id: entityId } : {}),
        ...(personalFocus && selectedIntent === 'customer_analysis' ? { personal_focus: personalFocus } : {}),
        ...(documentId && selectedIntent === 'knowledge_qa' ? { knowledge_document_id: documentId } : {}),
      });
      setRun({ ...next, result: { query, sections: [] } });
      setConversation(next.conversation_id);
      setQuestion('');
      refresh();
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setSending(false);
    }
  }

  async function changeHistory(id: string, action: 'archive' | 'restore' | 'delete') {
    setHistoryBusy(true);
    setError('');
    try {
      await api('/sales/preferences/conversation/' + id, 'PUT', { action });
      setRemoveConversation(undefined);
      if (conversation === id) { setConversation(undefined); setRun(null); setSource(null); }
      setAfter(undefined);
      refresh();
    } catch (cause) {
      setError(errorText(cause));
      setRemoveConversation(undefined);
    } finally {
      setHistoryBusy(false);
    }
  }

  async function openRun(id: string) {
    setError('');
    setConnection('');
    setSource(null);
    setSending(true);
    try {
      const next = await api<Run>('/agent/runs/' + id);
      setRun(next);
      setConversation(next.conversation_id);
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setSending(false);
    }
  }

  async function selectCustomer(id: string) {
    if (!run) return;
    setError('');
    setSending(true);
    try {
      const next = await api<Run>('/agent/runs/' + run.id + '/input', 'POST', { customer_id: id });
      setRun({ ...next, result: { query: run.result?.query ?? '', sections: [] } });
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setSending(false);
    }
  }

  async function cancel() {
    if (!run) return;
    setError('');
    setSending(true);
    try {
      setRun(await api<Run>('/agent/runs/' + run.id + '/cancel', 'POST'));
      setConnection('');
      refresh();
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setSending(false);
    }
  }

  useEffect(() => {
    if (!customerId || !launch || launched.current || !config.isSuccess) return;
    launched.current = true;
    setParams({ customer_id: customerId }, { replace: true });
    if (config.data.chat_configured) void submit(commands[0].query, 'customer_analysis');
    else setQuestion(commands[0].query);
    // The explicit customer-detail navigation triggers only the initial request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customerId, launch, config.isSuccess]);

  const knowledgeDisabled = config.data && (!config.data.embedding_configured || !config.data.knowledge_configured);
  const needsKnowledge = intent && !['customer_analysis', 'meeting_summary'].includes(intent);
  const blocked = (config.data && !config.data.chat_configured) || (needsKnowledge && knowledgeDisabled);
  const knowledgeSources = [...new Map((run?.result?.sections ?? []).flatMap((section) =>
    section?.citations.filter((item) => item.kind === 'knowledge').map((item) => [item.chunk_id, item]) ?? [])).values()];
  const historyItems = [...new Map((history.data?.items ?? []).slice().reverse()
    .map((item) => [item.conversation_id, item])).values()].reverse();
  const visibleHistory = historyItems.filter((item) => !historySearch.trim() ||
    (item.intent ? intentLabels[item.intent] : '销售问答').toLowerCase().includes(historySearch.trim().toLowerCase())
    || localTime(item.created_at).includes(historySearch.trim()));
  const workflowContext = new URLSearchParams();
  if (customerId) workflowContext.set('customer_id', customerId);
  if (entity.data && entityKind === 'opportunities' && entityId) workflowContext.set('opportunity_id', entityId);
  const activityContext = new URLSearchParams(workflowContext);
  if (entity.data && entityKind === 'activities' && entityId) activityContext.set('activity_id', entityId);

  return <div className={modern ? 'sales-view sales-copilot' : undefined}>
    <div className="page-heading">
      <div>
        {customerId && !modern && <Link to={'/customers/' + customerId}>返回客户详情</Link>}
        {!embedded && (modern ? <h1>AI 销售助手</h1>
          : <Typography.Title level={2}>{actor.role === 'manager' ? 'AI 管理助手' : 'AI 销售工作台'}</Typography.Title>)}
      </div>
      <Button disabled={sending} onClick={() => {
        setRun(null); setConversation(undefined); setQuestion(''); setError(''); setConnection(''); setSource(null);
      }}>新建对话</Button>
    </div>
    {config.data && !config.data.chat_configured && <Alert type="warning" showIcon message="聊天模型尚未配置，请联系管理员。" />}
    {knowledgeDisabled && <Alert type="info" showIcon message="产品知识检索需要配置向量模型和知识库存储。" />}
    {config.error && <Failure error={config.error} retry={() => void config.refetch()} />}
    {entity.error && <Failure error={entity.error} retry={() => void entity.refetch()} />}
    {document.error && <Failure error={document.error} retry={() => void document.refetch()} />}
    {actor.role !== 'admin' && !modern && <Space wrap className="sales-actions">
      {[
        ['/visit-preparation', '准备客户拜访'],
        ['/sales-followup?mode=meeting_summary', '总结会议纪要'],
        ['/sales-followup', '生成跟进建议'],
        ['/sales-followup?mode=email_draft', '生成邮件草稿'],
        ['/approvals?status=pending', '查看待审批事项'],
      ].map(([url, label]) => <Link key={url} className="ant-btn" to={url + (customerId
        ? (url.includes('?') ? '&' : '?') + 'customer_id=' + customerId : '')}>{label}</Link>)}
    </Space>}
    <div className="ai-layout">
      <Card title={customerId ? '该客户的执行历史' : '历史对话'} size="small">
        {modern && <Space direction="vertical" className="sales-history-tools">
          <Segmented size="small" options={[{ value: 'active', label: '最近' }, { value: 'archived', label: '归档' }]}
            value={historyMode} onChange={(value) => {
              setHistoryMode(value); setAfter(undefined); setConversation(undefined); setRun(null); setSource(null);
            }} disabled={sending || isActive(run)} />
          <Input aria-label="搜索会话" placeholder="搜索会话" value={historySearch} onChange={(event) => setHistorySearch(event.target.value)} />
        </Space>}
        {history.error && <Failure error={history.error} retry={() => void history.refetch()} />}
        {!history.isFetching && !historyItems.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无对话" />}
        <Space direction="vertical" className="ai-stack">
          {visibleHistory.map((item) => <div className={modern ? 'sales-history-row' : undefined} key={item.conversation_id}>
            <Button block type={item.conversation_id === conversation ? 'primary' : 'default'}
              disabled={sending} onClick={() => void openRun(item.id)}>
              {item.intent ? intentLabels[item.intent] : '销售问答'} · {localTime(item.created_at)}
            </Button>
            {modern && <Dropdown trigger={['click']} menu={{ items: [
              { key: 'archive', label: historyMode === 'archived' ? '恢复' : '归档', onClick: () =>
                void changeHistory(item.conversation_id, historyMode === 'archived' ? 'restore' : 'archive') },
              { key: 'delete', danger: true, label: '删除', onClick: () => setRemoveConversation(item.conversation_id) },
            ] }}>
              <Button type="text" icon={<EllipsisOutlined />} aria-label="会话操作" disabled={historyBusy || isActive(run)} />
            </Dropdown>}
          </div>)}
          {after && <Button onClick={() => setAfter(undefined)}>返回最新</Button>}
          {history.data?.next_cursor && <Button onClick={() => setAfter(history.data?.next_cursor ?? undefined)}>更早的对话</Button>}
        </Space>
        {(conversationRuns.data?.items.length ?? 0) > 1 && <div className="ai-conversation-runs">
          <Typography.Text type="secondary">此对话的执行</Typography.Text>
          {conversationRuns.data?.items.map((item) => <Button block key={item.id} type="text"
            disabled={sending || item.id === run?.id} onClick={() => void openRun(item.id)}>
            {localTime(item.created_at)} · {runLabels[item.status]}
          </Button>)}
        </div>}
      </Card>
      <div className="ai-stack">
        <Card title={modern ? undefined : '销售问答'} size="small">
          <Space wrap>
            {(modern ? [{ ...commands[0], label: '客户分析' }, { ...commands[1], label: '产品顾问' }]
              : commands.filter((command) => actor.role !== 'admin' || command.intent === 'knowledge_qa'))
              .map((command) => <Button key={command.label} size="small" onClick={() => {
                setIntent(command.intent);
                setQuestion(command.intent === 'knowledge_qa' || customerId || personalFocus ? command.query : '请为【客户全称】' + command.query);
              }}>{command.label}</Button>)}
            {modern && <>
              <Link className="ant-btn ant-btn-default ant-btn-sm" to={'/visit-preparation?' + workflowContext}
                onClick={onNavigate}>拜访准备</Link>
              {([['meeting_summary', '纪要分析'], ['email_draft', '邮件生成'], ['action_proposal', '任务规划']] as const)
                .map(([mode, label]) => <Link key={mode} className="ant-btn ant-btn-default ant-btn-sm"
                  onClick={onNavigate} to={'/sales-followup?' + new URLSearchParams({ ...Object.fromEntries(activityContext), mode })}>{label}</Link>)}
            </>}
          </Space>
          <div className="ai-compose">
            {actor.role !== 'admin' && <Select aria-label="问题类型" value={intent} placeholder="自动识别意图"
              allowClear onChange={setIntent} options={Object.entries(intentLabels).map(([value, label]) => ({ value, label }))} />}
            <Input.TextArea aria-label="销售问题" value={question} onChange={(event) => setQuestion(event.target.value)}
              maxLength={1000} rows={4} placeholder={customerId ? '询问此客户的需求或销售进展' : '输入问题，分析客户时请写出客户全称'} />
            <Space>
              <Button type="primary" loading={sending} disabled={!question.trim() || !!blocked || isActive(run)
                || Boolean(entityKind && entityId && !entity.isSuccess) || Boolean(intent === 'knowledge_qa' && documentId && !document.isSuccess)}
                onClick={() => void submit(question)}>发送</Button>
              {(isActive(run) || run?.status === 'awaiting_customer') &&
                <Button disabled={sending} onClick={() => void cancel()}>取消执行</Button>}
            </Space>
          </div>
        </Card>
        {error && <Alert showIcon type="error" message={error} />}
        {connection && <Alert showIcon type="warning" message={connection} action={<Button size="small"
          onClick={() => setStreamAttempt((value) => value + 1)}>重连</Button>} />}
        {run && <Card title="分析结果" size="small" extra={<Tag>{runLabels[run.status]}</Tag>}>
          <div aria-live="polite" className="ai-stack">
            {run.result?.query && <Typography.Text strong>{run.result.query}</Typography.Text>}
            {isActive(run) && <Typography.Text type="secondary">{stepLabels[run.step ?? ''] || runLabels[run.status]}</Typography.Text>}
            <AgentProgressList agents={run.agents} />
            {run.error_message && <Alert showIcon type="error" message={run.error_message}
              action={run.result?.query && <Button size="small" onClick={() => {
                setIntent(run.intent ?? undefined); setQuestion(run.result?.query ?? '');
              }}>重填问题</Button>} />}
            {run.result_unavailable && <Alert type="warning" message={run.result_unavailable} />}
            {run.status === 'awaiting_customer' && !!run.result?.candidates?.length && <div>
              <Typography.Paragraph>找到多个同名客户，请选择。</Typography.Paragraph>
              <Space wrap>
                {run.result.candidates.map((item) => <Button key={item.id} disabled={sending} onClick={() => void selectCustomer(item.id)}>
                  {[item.name, item.industry, item.owner, item.id.slice(0, 8)].filter(Boolean).join(' · ')}
                </Button>)}
              </Space>
            </div>}
            {run.result?.answer && <Alert type="info" message={run.result.answer} />}
            {run.result?.workflow && <Link onClick={onNavigate} to={(run.intent === 'visit_preparation' ? '/visit-preparation' : '/sales-followup')
              + '?run_id=' + run.id + (run.customer_id ? '&customer_id=' + run.customer_id : '')}>
              打开{run.intent ? intentLabels[run.intent] : '工作流'}详情
            </Link>}
            {run.result?.sections.map((section, index) => section && <section key={index} className="ai-answer">
              <Space wrap><Typography.Text strong>{section.category}</Typography.Text>
                <Tag>{kindLabels[section.kind]}</Tag>{section.priority && <Tag>优先级 {section.priority}</Tag>}</Space>
              <p className="ai-prewrap">{section.text}</p>
              <Space wrap>{section.citations.map((item) => <CitationButton key={sourceKey(item)} source={item} open={setSource} />)}</Space>
            </section>)}
            {run.duration_ms !== null && <Typography.Text type="secondary">
              {(run.duration_ms / 1000).toFixed(1)} 秒{run.model_name ? ' · ' + run.model_name : ''}
            </Typography.Text>}
          </div>
        </Card>}
      </div>
      <div className="ai-stack">
        {modern && entity.data && <Card title="当前业务" size="small">
          <Link to={'/sales/customers/' + entity.data.customer_id} onClick={onNavigate}>{entity.data.customer_name}</Link>
          {entity.data.kind !== 'customers' && <div>{entity.data.kind === 'activities'
            ? activityTypes[entity.data.label as keyof typeof activityTypes] ?? entity.data.label : entity.data.label}</div>}
        </Card>}
        {modern && document.data && !document.error && <Card title="当前资料" size="small">
          <Link to={'/sales/knowledge?document_id=' + document.data.id} onClick={onNavigate}>{document.data.name}</Link>
        </Card>}
        <Card title={personalFocus ? '个人业务来源' : '客户与 CRM 来源'} size="small">
          {(run?.result?.crm_summary ?? []).map((item) => <div className="ai-source-summary" key={item.id}>
            <CitationButton source={item} open={setSource} />
            <p className="ai-prewrap">{item.text}</p>
          </div>)}
          {!modern && !run?.result?.crm_summary?.length && <Typography.Text type="secondary">运行客户分析后显示。</Typography.Text>}
          {!!run?.result?.limited?.length && <Typography.Text type="secondary">
            部分记录仅展示近期条目。{run.result.limited.map((item) => customerGroups[item]).join('、')}
          </Typography.Text>}
        </Card>
        <Card title="产品知识引用" size="small">
          <Space direction="vertical">{knowledgeSources.map((item) => <CitationButton key={item.chunk_id} source={item} open={setSource} />)}</Space>
          {!modern && !knowledgeSources.length && <Typography.Text type="secondary">有文档依据的回答会列出来源。</Typography.Text>}
        </Card>
      </div>
    </div>
    <SourceDrawer source={source} close={() => setSource(null)} />
    <Modal title="删除会话" open={Boolean(removeConversation)} okText="删除" okButtonProps={{ danger: true }}
      cancelText="取消" confirmLoading={historyBusy} onCancel={() => setRemoveConversation(undefined)}
      onOk={() => { if (removeConversation) void changeHistory(removeConversation, 'delete'); }}>
      此对话将从历史列表移除。已写回的业务记录和审批仍可查询。
    </Modal>
  </div>;
}
