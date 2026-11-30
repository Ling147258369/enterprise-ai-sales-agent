import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Calendar, DatePicker, Descriptions, Drawer, Empty, Input, Segmented, Select, Skeleton, Space, Table, Tag, Timeline } from 'antd';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import type { Dayjs } from 'dayjs';
import { api, localTime, stages, statuses, type Page, type Row, type User } from '../api/client';
import { Failure } from '../components/Feedback';
import { EntityEditor, TransitionEditor } from './EntityEditor';
import { activityTypes, availableTransitions, statusOptions } from './entityConfig';
import { localDay, money, SalesMetrics, useSalesSummary } from './SalesDashboard';

type Kind = 'tasks' | 'activities' | 'opportunities';
type Audit = { id: string; action: string; created_at: string; reason?: string; transition?: { from: string; to: string } };
const types: Record<string, string> = activityTypes;
const priorities: Record<string, string> = { high: '高', medium: '中', low: '低' };
const polling = { refetchInterval: 12000, refetchIntervalInBackground: false } as const;
const timestamp = (date: Dayjs) => date.format('YYYY-MM-DD') + 'T00:00:00+08:00';
const display = (row: Row) => String(row.title || types[String(row.type)] || '记录');

function source(row: Row) {
  if (row.origin === 'ai') return 'AI 确认写回';
  if (row.source_activity_id) return '活动后续';
  return row.created_by === row.assignee_id ? '自行创建' : '主管分配';
}

export function SalesRecordDrawer({ id, kind, actor, close, proposal, clearProposal }: {
  id: string; kind: Kind; actor: User; close: () => void; proposal?: { content: string; customerId: string }; clearProposal?: () => void;
}) {
  const cache = useQueryClient();
  const [operation, setOperation] = useState<'edit' | 'transition'>();
  const detail = useQuery({ queryKey: ['crm', 'sales-record', kind, id, actor.id],
    queryFn: () => api<Row>('/' + kind + '/' + encodeURIComponent(id)), ...polling });
  const row = detail.isError ? undefined : detail.data;
  const timeline = useQuery({ queryKey: ['crm', 'sales-timeline', kind, id, actor.id],
    queryFn: () => api<{ items: Audit[] }>('/' + kind + '/' + encodeURIComponent(id) + '/timeline'),
    enabled: !!row, ...polling });
  const linked = useQuery({ queryKey: ['crm', 'sales-related-tasks', id, actor.id],
    queryFn: () => api<Page>('/tasks?'+ new URLSearchParams({ source_activity_id: id })), enabled: !!row && kind === 'activities', ...polling });
  const customer = useQuery({ queryKey: ['crm', 'customer', row?.customer_id],
    queryFn: () => api<Row>('/customers/' + row?.customer_id), enabled: !!row });
  const values = kind === 'opportunities' ? stages : statuses;
  const state = String(kind === 'opportunities' ? row?.stage : row?.status);
  const transition = kind !== 'activities' || row?.type === 'visit';
  const editable = row && !row.archived_at && !customer.data?.archived_at
    && !(kind === 'tasks' && ['done', 'cancelled'].includes(state));
  const plan = kind === 'activities' && editable && row.type === 'visit' && ['open', 'in_progress'].includes(state)
    && proposal?.customerId === row.customer_id ? proposal?.content : undefined;
  const stopEditing = () => { setOperation(undefined); if (proposal) clearProposal?.(); };
  const saved = async () => { stopEditing(); await cache.invalidateQueries({ queryKey: ['crm'] }); };
  const assistant = (row && '/sales/ai-assistant?' + new URLSearchParams({ entity: kind, entity_id: row.id })) || '';
  return <Drawer title={row ? display(row) : '记录详情'} width="min(620px, 100vw)" open onClose={close}>
    {detail.isPending && <Skeleton active />}
    {detail.error && <Failure error={detail.error} retry={() => void detail.refetch()} />}
    {row && <div className="sales-stack">
      <Space wrap>
        <Tag color={state === 'done' || state === 'won' ? 'green' : 'blue'}>{values[state]}</Tag>
        {editable && <Button onClick={() => setOperation('edit')}>编辑</Button>}
        {editable && transition && availableTransitions(kind, state, false).length > 0
          && <Button type="primary" onClick={() => setOperation('transition')}>{kind === 'opportunities' ? '变更阶段' : '更新状态'}</Button>}
        <Link to={assistant}>交给 AI 分析</Link>
      </Space>
      <Descriptions column={1} size="small" items={[
        { key: 'customer', label: '客户', children: <Link to={'/sales/customers/' + row.customer_id}>{customer.data?.name ?? '客户详情'}</Link> },
        ...(row.opportunity_id ? [{ key: 'deal', label: '商机', children: <Link to={'/sales/opportunities?focus=' + row.opportunity_id}>查看关联商机</Link> }] : []),
        ...(kind === 'activities' ? [{ key: 'time', label: '活动时间', children: localTime(row.occurred_at) }] : []),
        ...(kind === 'opportunities' ? [
          { key: 'value', label: '商机金额', children: money(Number(row.amount)) },
          { key: 'expected', label: '预计成交', children: row.expected_close_date ?? '—' },
        ] : []),
        ...(kind === 'tasks' ? [
          { key: 'due', label: '截止时间', children: localTime(row.due_at) },
          { key: 'source', label: '来源', children: source(row) },
          { key: 'priority', label: '优先级', children: priorities[String(row.priority)] },
          ...(row.source_activity_id ? [{ key: 'activity', label: '关联活动', children:
            <Link to={'/sales/activities?focus=' + row.source_activity_id}>查看活动</Link> }] : []),
        ] : []),
        { key: 'updated', label: '最后更新', children: localTime(row.updated_at) },
      ]} />
      {(row.content || row.description || row.notes) && <section><h3>{row.type === 'visit' ? '拜访方案' : '记录'}</h3>
        <div className="record-body">{row.content || row.description || row.notes}</div></section>}
      {kind === 'activities' && <Space wrap>
        {row.type === 'visit' && <Link to={'/visit-preparation?' + new URLSearchParams({
          customer_id: String(row.customer_id), ...(state === 'open' || state === 'in_progress' ? { activity_id: row.id } : {}),
        })}>AI 拜访准备</Link>}
        {row.status === 'done' && <Link to={'/sales-followup?' + new URLSearchParams({
          customer_id: String(row.customer_id), activity_id: row.id,
        })}>分析纪要并生成跟进</Link>}
      </Space>}
      {row.visit_result && <section><h3>会议纪要</h3><div className="record-body">{row.visit_result}</div></section>}
      {kind === 'activities' && <section><h3>关联任务</h3>
        {linked.isPending && <Skeleton active paragraph={{ rows: 1 }} />}
        {linked.error && <Failure error={linked.error} retry={() => void linked.refetch()} />}
        {linked.data?.items.map((task) => <div key={task.id}><Link to={'/sales/tasks?focus=' + task.id}>{task.title}</Link> · {source(task)}</div>)}
        {linked.data?.items.length === 0 && <span className="muted">暂无任务</span>}
      </section>}
      <section><h3>操作记录</h3>
        {timeline.error && <Failure error={timeline.error} retry={() => void timeline.refetch()} />}
        <Timeline items={(timeline.data?.items ?? []).map((item) => ({ key: item.id, children:
          <><span>{item.transition ? values[item.transition.from] + ' → ' + values[item.transition.to]
            : ({ created: '创建', updated: '编辑', archived: '归档' } as Record<string, string>)[item.action] ?? item.action}</span>
          <br /><time>{localTime(item.created_at)}</time>{item.reason && <div className="record-body">{item.reason}</div>}</>,
        }))} />
      </section>
      {(operation === 'edit' || plan) && <EntityEditor kind={kind} actor={actor} row={row} visitPlan={plan}
        onClose={stopEditing} onSaved={saved} />}
      {operation === 'transition' && <TransitionEditor kind={kind} actor={actor} row={row} onClose={() => setOperation(undefined)} onSaved={saved} />}
    </div>}
  </Drawer>;
}

export function SalesRecords({ actor, kind }: { actor: User; kind: 'tasks' | 'activities' }) {
  const [params, setParams] = useSearchParams();
  const { state } = useLocation();
  const cache = useQueryClient();
  const summary = useSalesSummary(actor);
  const task = kind === 'tasks';
  const view = params.get('view') ?? 'list';
  const scope = params.get('scope') ?? '全部';
  const focus = params.get('focus');
  const create = params.get('create');
  const proposal = params.get('apply_plan') === '1' && typeof state?.visitPlan === 'string' && typeof state?.customerId === 'string'
    ? { content: state.visitPlan.slice(0, 30000), customerId: state.customerId as string } : undefined;
  const [date, setDate] = useState(localDay);
  const [range, setRange] = useState<[Dayjs, Dayjs]>();
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState<string>();
  const today = localDay();
  const dayRange = view === 'calendar' ? [date.startOf('month'), date.startOf('month').add(1, 'month')]
    : range ? [range[0], range[1].add(1, 'day')] : undefined;
  const filters: Record<string, string> = { limit: '20' };
  if (search) filters.q = search;
  if (status) filters.status = status;
  if (dayRange) {
    filters[task ? 'due_from' : 'since'] = timestamp(dayRange[0]);
    filters[task ? 'due_before' : 'before'] = task ? new Date(Date.parse(timestamp(dayRange[1])) - 1).toISOString() : timestamp(dayRange[1]);
  }
  if (task && scope === '今天') {
    filters.pending = 'true';
    filters.due_from = timestamp(today);
    filters.due_before = new Date(Date.parse(timestamp(today.add(1, 'day'))) - 1).toISOString();
  } else if (task && scope === '待办') filters.pending = 'true';
  else if (task && scope === '已完成') filters.status = 'done';
  else if (task && scope === '逾期') {
    filters.pending = 'true';
    // The current minute keeps polling on the same cache key.
    filters.due_before = new Date(Math.floor(Date.now() / 60000) * 60000).toISOString();
  }
  const filterString = new URLSearchParams(filters).toString();
  const [pagination, setPagination] = useState<{ filters: string; cursors: string[] }>();
  const cursors = pagination?.filters === filterString ? pagination.cursors : [];
  const query = useQuery({ queryKey: ['crm', 'sales-list', actor.id, kind, filterString, cursors.at(-1)],
    queryFn: () => api<Page>('/' + kind + '?' + filterString + (cursors.length ? '&cursor=' + encodeURIComponent(cursors.at(-1)!) : '')),
    ...polling });
  const rows = query.isError ? [] : query.data?.items ?? [];
  const set = (key: string, value?: string) => setParams((current) => {
    const next = new URLSearchParams(current);
    if (value) next.set(key, value);
    else next.delete(key);
    return next;
  });
  const rowLink = (row: Row) => <Button type="link" onClick={() => set('focus', row.id)}>{display(row)}</Button>;
  const snapshot = summary.data;
  return <div className="sales-view">
    <header className="sales-page-heading"><h1>{task ? '我的任务' : '拜访与跟进'}</h1>
      <Space wrap>
        {!task && <Link className="ant-btn ant-btn-default" to="/visit-preparation">AI 拜访准备</Link>}
        {!task && <Button onClick={() => set('create', 'followup')}>记录跟进</Button>}
        <Button type="primary" onClick={() => set('create', task ? '1' : 'visit')}>{task ? '创建任务' : '创建拜访'}</Button>
      </Space>
    </header>
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {snapshot && <SalesMetrics items={task ? [
      ['今日待办', snapshot.task_counts.today, '?scope=今天'], ['进行中', snapshot.task_counts.in_progress],
      ['已完成', snapshot.task_counts.done, '?scope=已完成'], ['逾期', snapshot.task_counts.overdue, '?scope=逾期'],
    ] : [['本周拜访', snapshot.visit_counts.week], ['待执行', snapshot.visit_counts.open],
      ['进行中', snapshot.visit_counts.in_progress], ['已完成', snapshot.visit_counts.done]]} />}
    <section className="table-card">
      <div className="sales-record-toolbar">
        <Segmented options={task ? ['全部', '今天', '待办', '已完成', '逾期'] : [
          { value: 'list', label: '列表' }, { value: 'calendar', label: '日历' }, { value: 'timeline', label: '时间线' },
        ]} value={task ? scope : view} onChange={(value) => set(task ? 'scope' : 'view', String(value))} />
        {task && <Segmented options={[{ value: 'list', label: '列表' }, { value: 'calendar', label: '日历' }]}
          value={view} onChange={(value) => set('view', value)} />}
        <Input.Search aria-label={task ? '搜索任务' : '搜索活动'} placeholder={task ? '搜索任务' : '搜索活动'}
          allowClear maxLength={200} onSearch={setSearch} />
        {!task && <Select aria-label="筛选活动状态" placeholder="活动状态" options={statusOptions} allowClear
          onChange={setStatus} />}
        {view !== 'calendar' && !task && <DatePicker.RangePicker onChange={(value) =>
          setRange(value?.[0] && value[1] ? [value[0], value[1]] : undefined)} />}
      </div>
      <div className="sales-sync"><time>最后同步 {query.dataUpdatedAt ? localTime(query.dataUpdatedAt) : '—'}</time>
        <Button type="link" loading={query.isFetching} onClick={() => void query.refetch()}>刷新</Button></div>
      {query.error && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.isPending && <Skeleton active />}
      {view === 'calendar' ? <Calendar fullscreen={false} value={date} onChange={setDate} cellRender={(day, info) =>
        info.type !== 'date' ? info.originNode : rows.filter((row) => localDayOf(row[task ? 'due_at' : 'occurred_at']) === day.format('YYYY-MM-DD'))
          .map((row) => <div className="sales-calendar-entry" key={row.id}>{rowLink(row)}</div>)} />
        : view === 'timeline' ? (rows.length ? <Timeline items={[...rows].sort((a, b) =>
          String(b.occurred_at).localeCompare(String(a.occurred_at))).map((row) => ({ key: row.id,
          children: <>{rowLink(row)} · {localTime(row.occurred_at)}<div className="record-body">{row.visit_result || row.content}</div></>,
        }))} /> : !query.isPending && <Empty description="没有匹配活动" />)
          : <Table<Row> rowKey="id" dataSource={rows} pagination={false} scroll={{ x: 650 }} columns={[
            { title: task ? '任务名称' : '活动', render: (_, row) => rowLink(row) },
            ...(task ? [
              { title: '来源', render: (_: unknown, row: Row) => source(row) },
              { title: '优先级', render: (_: unknown, row: Row) => priorities[String(row.priority)] },
            ] : [{ title: '内容', render: (_: unknown, row: Row) => String(row.content).slice(0, 65) }]),
            { title: task ? '截止时间' : '活动时间', render: (_, row) => localTime(row[task ? 'due_at' : 'occurred_at']) },
            { title: '状态', render: (_, row) => <Tag>{statuses[String(row.status)]}</Tag> },
          ]} />}
      <div className="pager">
        <Button disabled={!cursors.length} onClick={() => setPagination({ filters: filterString, cursors: cursors.slice(0, -1) })}>上一页</Button>
        <span>第 {cursors.length + 1} 页</span>
        <Button disabled={!query.data?.next_cursor} onClick={() =>
          setPagination({ filters: filterString, cursors: [...cursors, query.data!.next_cursor!] })}>下一页</Button>
      </div>
    </section>
    {create && <EntityEditor kind={kind} actor={actor} visit={create === 'visit'} onClose={() => set('create')}
      onSaved={async () => { set('create'); await cache.invalidateQueries({ queryKey: ['crm'] }); }} />}
    {focus && <SalesRecordDrawer key={kind + focus} id={focus} kind={kind} actor={actor} close={() => set('focus')}
      proposal={proposal} clearProposal={() => set('apply_plan')} />}
  </div>;
}

function localDayOf(value: Row[string]) {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date(String(value)));
}
