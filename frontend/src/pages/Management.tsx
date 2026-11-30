import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { Alert, Badge, Button, Calendar, Card, DatePicker, Drawer, Empty, Input, InputNumber, Modal, Popover, Progress, Segmented,
  Select, Skeleton, Space, Statistic, Table, Tabs, Tag, Timeline, Tooltip } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import type { Dayjs } from 'dayjs';
import { api, localTime, stages, statuses } from '../api/client';
import type { Page, Row, User } from '../api/client';
import { Failure } from '../components/Feedback';
import { SwipeDeck } from '../components/SwipeDeck';
import { useOwnerOptions } from './EntityPage';
import { activityTypes } from './entityConfig';
import { CustomerSelect } from '../components/SalesFields';
import { BellOutlined } from '@ant-design/icons';

type Deal = { owner_id: string; stage: string; count: number; amount: string };
type Summary = {
  customers: Record<string, number>;
  industries: { owner_id: string; industry: string | null; count: number }[];
  risks: Record<string, number>;
  deals: Deal[];
  pending: Record<string, number>;
  overdue: Record<string, number>;
  activities: { owner_id: string; status: string; count: number }[];
  visits_this_week: Record<string, number>;
};
type ClosedDeal = Deal & { date: string };
type Goal = { month: string; amount: string; member_id: string; version: number };
type Performance = { closed: ClosedDeal[]; goals: Goal[] };
type ActivityEvent = { id: string; action: string; actor_id: string; created_at: string;
  transition?: { from: string; to: string } };
const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
const activityLabels: Record<string, string> = activityTypes;
const isOpen = (deal: Deal) => !['won', 'lost'].includes(deal.stage);
const currency = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' });
const live = { refetchInterval: 12000, refetchIntervalInBackground: false, refetchOnWindowFocus: true } as const;

function useSummary(actor: User) {
  return useQuery({
    queryKey: ['crm', 'management-summary', actor.id],
    queryFn: () => api<Summary>('/management/summary'),
    ...live,
  });
}

export function ManagementNotifications({ actor }: { actor: User }) {
  const summary = useSummary(actor);
  const overdue = summary.data ? sum(Object.values(summary.data.overdue)) : undefined;
  return <Popover title="团队提醒" trigger="click" content={<Space direction="vertical">
    {summary.isPending && <span>正在读取团队提醒</span>}
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {overdue !== undefined && (overdue > 0
      ? <Link to="/management/activities">查看逾期任务（{overdue}）</Link>
      : <span>暂无逾期任务</span>)}
  </Space>}>
    <Badge count={overdue ?? 0} size="small"><Button aria-label="团队提醒" icon={<BellOutlined />} /></Badge>
  </Popover>;
}

function Heading({ title, children }: { title: string; children?: React.ReactNode }) {
  return <div className="management-heading"><h1>{title}</h1>{children}</div>;
}

function Metrics({ items }: { items: { label: string; value: number | string; to?: string }[] }) {
  return <div className="management-metrics">{items.map(({ label, value, to }) => {
    const metric = <Statistic title={label} value={value} valueStyle={{ fontVariantNumeric: 'tabular-nums' }}
      formatter={(display) => <span className="management-metric-value" key={value}>{display}</span>} />;
    return to ? <Link className="management-metric glass-panel" key={label} to={to}>{metric}</Link>
      : <div className="management-metric glass-panel" key={label}>{metric}</div>;
  })}</div>;
}

function usePerformance(actor: User, start: string, end: string) {
  return useQuery({
    queryKey: ['crm', 'management-performance', actor.id, start, end],
    queryFn: () => api<Performance>('/management/performance?' + new URLSearchParams({ start, end })),
    ...live,
  });
}

function shanghaiToday() {
  return dayjs(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()));
}

function periodRange(period: string, date: Dayjs): [Dayjs, Dayjs] {
  if (period === '本周') {
    const monday = date.startOf('day').subtract((date.day() + 6) % 7, 'day');
    return [monday, monday.add(7, 'day')];
  }
  if (period === '本季度') {
    const start = date.startOf('month').subtract(date.month() % 3, 'month');
    return [start, start.add(3, 'month')];
  }
  if (period === '本年度') return [date.startOf('year'), date.startOf('year').add(1, 'year')];
  return [date.startOf('month'), date.startOf('month').add(1, 'month')];
}

function GoalEditor({ actor, owner, onClose }: { actor: User; owner?: string; onClose: () => void }) {
  const cache = useQueryClient();
  const options = useOwnerOptions(actor);
  const [member, setMember] = useState(owner ?? actor.id);
  const [month, setMonth] = useState(shanghaiToday().startOf('month'));
  const [amount, setAmount] = useState<string | null>(null);
  const start = month.format('YYYY-MM-DD');
  const query = usePerformance(actor, start, month.add(1, 'month').format('YYYY-MM-DD'));
  const goal = query.data?.goals.find(({ member_id }) => member_id === member);
  const save = useMutation({
    mutationFn: () => api('/management/goals/' + member + '/' + start, 'PUT', {
      version: goal?.version ?? 0, amount,
    }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ['crm', 'management-performance'] });
      onClose();
    },
  });
  return <Modal title="设置月度销售目标" open onCancel={onClose} onOk={() => save.mutate()} okText="保存"
    cancelText="取消" confirmLoading={save.isPending} okButtonProps={{ disabled: !query.data || amount === null }}>
    {query.error && <Failure error={query.error} retry={() => void query.refetch()} />}
    {save.error && <Failure error={save.error} retry={() => { save.reset(); void query.refetch(); }} />}
    <Space direction="vertical" className="management-goal-form">
      <Select aria-label="目标归属" value={member} onChange={(value) => { setMember(value); setAmount(null); save.reset(); }}
        options={[{ value: actor.id, label: '团队目标' }, ...(options.data ?? []).filter(({ value }) => value !== actor.id)]} />
      <DatePicker picker="month" aria-label="目标月份" value={month} allowClear={false}
        onChange={(value) => { if (value) { setMonth(value.startOf('month')); setAmount(null); save.reset(); } }} />
      <div>现有目标 {query.isPending ? '加载中' : goal ? currency.format(Number(goal.amount)) : '未设置'}</div>
      <InputNumber<string> aria-label="目标金额" placeholder="目标金额（CNY）" stringMode min="0" precision={2}
        value={amount} onChange={setAmount} controls={false} />
    </Space>
  </Modal>;
}

export function ManagementDashboard({ actor, mode = 'dashboard' }: {
  actor: User; mode?: 'dashboard' | 'analytics' | 'performance';
}) {
  const summary = useSummary(actor);
  const owners = useOwnerOptions(actor);
  const [owner, setOwner] = useState<string>();
  const [period, setPeriod] = useState('本月');
  const [custom, setCustom] = useState<[Dayjs, Dayjs]>();
  const [editingGoal, setEditingGoal] = useState(false);
  const [start, end] = period === '自定义' && custom ? custom : periodRange(period, shanghaiToday());
  const startDate = start.format('YYYY-MM-DD');
  const endDate = end.format('YYYY-MM-DD');
  const performance = usePerformance(actor, startDate, endDate);
  const title = { dashboard: '经营工作台', analytics: '经营分析', performance: '目标与业绩' }[mode];
  const deals = summary.data?.deals.filter((deal) => !owner || deal.owner_id === owner) ?? [];
  const amount = (rows: Deal[]) => currency.format(sum(rows.map((row) => Number(row.amount))));
  const count = (rows: Deal[]) => sum(rows.map((row) => row.count));
  const total = (values: Record<string, number>) => owner ? values[owner] ?? 0 : sum(Object.values(values));
  const closed = performance.data?.closed.filter((deal) => !owner || deal.owner_id === owner) ?? [];
  const wins = closed.filter(({ stage }) => stage === 'won');
  const actual = sum(wins.map(({ amount }) => Number(amount)));
  const fullMonths = start.date() === 1 && end.date() === 1;
  const goals = performance.data?.goals.filter((goal) => goal.member_id === (owner ?? actor.id)) ?? [];
  const months = end.diff(start, 'month');
  const target = fullMonths && (!owner || owner !== actor.id) && goals.length === months && months > 0
    ? sum(goals.map(({ amount }) => Number(amount))) : undefined;
  const completion = target && target > 0 ? actual / target * 100 : undefined;
  const buckets = new Map<string, number>();
  for (const deal of wins) {
    const key = end.diff(start, 'day') > 45 ? deal.date.slice(0, 7) : deal.date;
    buckets.set(key, (buckets.get(key) ?? 0) + Number(deal.amount));
  }
  const maximum = Math.max(1, ...buckets.values());
  const industries = new Map<string, number>();
  for (const row of summary.data?.industries ?? []) {
    if (owner && owner !== row.owner_id) continue;
    const label = row.industry || '未填写行业';
    industries.set(label, (industries.get(label) ?? 0) + row.count);
  }
  return <>
    <Heading title={title}>{mode === 'performance' && <Button type="primary" onClick={() => setEditingGoal(true)}>设置月度目标</Button>}</Heading>
    <div className="toolbar">
      <Segmented options={['本周', '本月', '本季度', '本年度', '自定义']} value={period} onChange={setPeriod} />
      {period === '自定义' && <DatePicker.RangePicker allowClear={false} value={custom
        ? [custom[0], custom[1].subtract(1, 'day')] : [start, end.subtract(1, 'day')]}
        onChange={(value) => { if (value?.[0] && value[1]) setCustom([value[0], value[1].add(1, 'day')]); }} />}
      <Select aria-label="负责人" placeholder="全部负责人" allowClear
        style={{ minWidth: 160 }} options={owners.data} value={owner} onChange={setOwner} />
    </div>
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {performance.error && <Failure error={performance.error} retry={() => void performance.refetch()} />}
    {summary.isPending && <Skeleton active />}
    {summary.data && <>
      <Metrics items={[
        { label: '区间赢单金额', value: performance.data ? currency.format(actual) : '—', to: '/opportunities?stage=won' },
        { label: '区间销售目标', value: target === undefined ? '—' : currency.format(target), to: '/management/performance' },
        { label: '目标完成率', value: completion === undefined ? '—' : completion.toFixed(1) + '%' },
        { label: '当前进行中商机金额', value: amount(deals.filter(isOpen)), to: '/opportunities' },
        { label: '当前进行中商机', value: count(deals.filter(isOpen)), to: '/opportunities' },
        { label: '风险商机（预计日期已过）', value: total(summary.data.risks), to: '/opportunities?risk=true' },
        { label: '目标差距', value: target === undefined ? '—' : currency.format(Math.max(0, target - actual)) },
        { label: '客户', value: total(summary.data.customers), to: '/customers' },
        { label: '待办任务', value: total(summary.data.pending), to: '/tasks' },
        { label: '逾期任务', value: total(summary.data.overdue), to: '/management/activities' },
      ]} />
      {mode === 'performance' && <Alert showIcon type="info"
        message="目标按完整且已设置的月份汇总。区间赢单以商机阶段审计为准，历史无审计记录的赢单仅显示在累计业绩中。" />}
      {completion !== undefined && <Progress percent={Math.min(100, Number(completion.toFixed(1)))} status="active" />}
      <div className="management-pair">
        <Card title="区间赢单趋势">
          {performance.isPending ? <Skeleton active /> : buckets.size === 0 ? <Empty description="该区间暂无可核实的赢单" />
            : <div className="management-trend">{[...buckets].map(([date, value]) => <div key={date} className="management-chart-row">
              <span>{date}</span><Tooltip title={currency.format(value)}>
                <Progress percent={value * 100 / maximum} showInfo={false} />
              </Tooltip><span>{currency.format(value)}</span>
            </div>)}</div>}
        </Card>
        <Card title="区间赢单 / 输单">
          <Statistic title="赢单" value={performance.data ? count(wins) : '—'} />
          <Statistic title="输单" value={performance.data ? count(closed.filter(({ stage }) => stage === 'lost')) : '—'} />
        </Card>
      </div>
      {mode === 'analytics' && <Card title="客户行业分布（当前）">
        {industries.size === 0 ? <Empty description="暂无客户行业记录" /> : [...industries]
          .sort((first, second) => second[1] - first[1]).map(([label, value]) => <div className="management-chart-row" key={label}>
            <span>{label}</span><Progress percent={value * 100 / total(summary.data.customers)} showInfo={false} /><span>{value}</span>
          </div>)}
      </Card>}
      <div className="management-pair">
        <Card title="商机阶段分布">
          {Object.entries(stages).map(([stage, label]) => {
            const value = count(deals.filter((deal) => deal.stage === stage));
            return <div key={stage} className="management-chart-row">
              <Link to={'/opportunities?stage=' + stage}>{label}</Link>
              <Progress percent={count(deals) ? value * 100 / count(deals) : 0} showInfo={false} />
              <span>{value}</span>
            </div>;
          })}
        </Card>
        <Card title="成员赢单金额（所选区间）">
          <Table size="small" rowKey="value" pagination={{ pageSize: 5 }}
            loading={performance.isPending}
            dataSource={(owners.data ?? []).filter(({ value }) => !owner || value === owner).map((member) => ({
              ...member, amount: sum(wins.filter((deal) => deal.owner_id === member.value)
                .map((deal) => Number(deal.amount))),
            })).sort((a, b) => b.amount - a.amount)}
            columns={[{ title: '成员', dataIndex: 'label' }, { title: '赢单商机', dataIndex: 'amount',
              render: (value: number) => currency.format(value) }]} />
        </Card>
      </div>
      {mode === 'dashboard' && <div className="management-pair">
        <Card title="最近录入的活动"><Records actor={actor} kind="activities" sync compact /></Card>
        <Card title="经营简报"><Empty description="团队 AI 经营简报待接入" image={Empty.PRESENTED_IMAGE_SIMPLE} /></Card>
      </div>}
    </>}
    {editingGoal && <GoalEditor actor={actor} owner={owner} onClose={() => setEditingGoal(false)} />}
  </>;
}

type RecordKind = 'customers' | 'contacts' | 'opportunities' | 'activities' | 'tasks';
const memberFilter = { customers: 'owner_id', contacts: 'owner_id', opportunities: 'owner_id',
  activities: 'created_by', tasks: 'assignee_id' } as const;

function Records({ actor, kind, filters = {}, sync = false, compact = false, view = '列表' }: {
  actor: User; kind: RecordKind; filters?: Record<string, string>;
  sync?: boolean; compact?: boolean; view?: string;
}) {
  const [cursors, setCursors] = useState<string[]>([]);
  const [detailId, setDetailId] = useState<string>();
  const owners = useOwnerOptions(actor);
  const params = new URLSearchParams({ ...filters, limit: compact ? '5' : '20' });
  if (cursors.length) params.set('cursor', cursors[cursors.length - 1]);
  const url = '/' + kind + '?' + params;
  const query = useQuery({
    queryKey: ['crm', 'management-records', actor.id, url],
    queryFn: () => api<Page>(url),
    ...(sync ? live : {}),
  });
  const detail = useQuery({
    queryKey: ['crm', 'management-detail', actor.id, kind, detailId],
    queryFn: () => api<Row>('/' + kind + '/' + detailId),
    enabled: Boolean(detailId),
    ...(sync ? live : {}),
  });
  const rows = query.data?.items ?? [];
  const label = (row: Row) => kind === 'activities' ? activityLabels[String(row.type)] : String(row.name ?? row.title ?? '—');
  const tasks = useQuery({
    queryKey: ['crm', 'activity-tasks', actor.id, detailId],
    queryFn: () => api<Page>('/tasks?' + new URLSearchParams({ source_activity_id: detailId ?? '', limit: '20' })),
    enabled: kind === 'activities' && Boolean(detailId),
    ...live,
  });
  const timeline = useQuery({
    queryKey: ['crm', 'activity-timeline', actor.id, detailId],
    queryFn: () => api<{ items: ActivityEvent[] }>('/activities/' + detailId + '/timeline'),
    enabled: kind === 'activities' && Boolean(detailId),
    ...live,
  });
  const customerLink = (id: Row[string]) => id ? <Link to={'/customers/' + id}>客户详情</Link> : null;
  const columns: ColumnsType<Row> = [{
    title: '记录', render: (_value, row) => kind === 'customers'
      ? <Link to={'/customers/' + row.id}>{label(row)}</Link>
      : <Button type="link" onClick={() => setDetailId(row.id)}>{label(row)}</Button>,
  }];
  if (kind === 'activities') columns.push(
    { title: '记录人', dataIndex: 'created_by', render: (id) => owners.data?.find((item) => item.value === id)?.label ?? '—' },
    { title: '活动时间', dataIndex: 'occurred_at', render: localTime },
    { title: '状态', dataIndex: 'status', render: (status: string) => <Tag>{statuses[status]}</Tag> },
  );
  if (kind === 'opportunities') columns.push(
    { title: '金额', dataIndex: 'amount', render: (value) => currency.format(Number(value)) },
    { title: '阶段', dataIndex: 'stage', render: (value: string) => stages[value] },
  );
  if (kind === 'tasks') columns.push(
    { title: '状态', dataIndex: 'status', render: (value: string) => <Tag>{statuses[value]}</Tag> },
    { title: '截止时间', dataIndex: 'due_at', render: localTime },
    { title: '来源', dataIndex: 'origin', render: (value: string) => value === 'ai' ? 'AI 审批写回' : '手动创建' },
  );
  if (kind !== 'customers') columns.push({ title: '关联客户', dataIndex: 'customer_id', render: customerLink });
  const board = kind === 'opportunities' ? stages : statuses;
  return <>
    {sync && <Space wrap className="management-sync">
      <span className="muted">最后同步 {query.dataUpdatedAt ? localTime(query.dataUpdatedAt) : '—'}</span>
      <Button size="small" loading={query.isFetching} onClick={() => {
        void query.refetch();
        if (detailId) {
          void detail.refetch();
          if (kind === 'activities') {
            void tasks.refetch();
            void timeline.refetch();
          }
        }
      }}>刷新</Button>
    </Space>}
    {query.error && <Failure error={query.error} retry={() => void query.refetch()} />}
    {query.isPending && <Skeleton active />}
    {query.data && !query.error && (view === '日历' ? <Calendar fullscreen={false} cellRender={(date, info) => {
      if (info.type !== 'date') return info.originNode;
      return rows.filter((row) => {
        const timestamp = new Date(String(row.occurred_at));
        return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(timestamp) === date.format('YYYY-MM-DD');
      }).map((row) => <Button size="small" key={row.id} onClick={() => setDetailId(row.id)}>{label(row)}</Button>);
    }} /> : view === '看板' ? <div className="management-board">
      {Object.entries(board).map(([key, title]) => <Card key={key} size="small" title={title}>
        {rows.filter((row) => (kind === 'opportunities' ? row.stage : row.status) === key)
          .map((row) => <Button type="text" key={row.id} onClick={() => setDetailId(row.id)}>{label(row)}</Button>)}
      </Card>)}
    </div> : <Table size={compact ? 'small' : 'middle'} rowKey="id" columns={columns} dataSource={rows}
      scroll={{ x: 'max-content' }} pagination={false} />)}
    {!compact && (cursors.length > 0 || query.data?.next_cursor) && <div className="pager">
      <Button disabled={!cursors.length} onClick={() => setCursors(cursors.slice(0, -1))}>上一页</Button>
      <Button disabled={!query.data?.next_cursor}
        onClick={() => query.data?.next_cursor && setCursors([...cursors, query.data.next_cursor])}>下一页</Button>
    </div>}
    <Drawer open={Boolean(detailId)} onClose={() => setDetailId(undefined)} title={detail.data ? label(detail.data) : '记录详情'}>
      {detail.error && <Failure error={detail.error} retry={() => void detail.refetch()} />}
      {detail.isLoading && <Skeleton active />}
      {detail.data && !detail.error && <Space direction="vertical">
        {customerLink(detail.data.customer_id)}
        {kind === 'activities' && <>
          <span>活动时间 {localTime(detail.data.occurred_at)}</span>
          <span>记录人 {owners.data?.find(({ value }) => value === detail.data?.created_by)?.label ?? '—'}</span>
          <Tag>{statuses[String(detail.data.status)]}</Tag>
          {detail.data.opportunity_id && <Link to={'/opportunities?focus=' + detail.data.opportunity_id}>关联商机</Link>}
        </>}
        {kind === 'tasks' && <Tag>{statuses[String(detail.data.status)]}</Tag>}
        {kind === 'opportunities' && <span>{stages[String(detail.data.stage)]} · {currency.format(Number(detail.data.amount))}</span>}
        {kind === 'contacts' && <span>{[detail.data.title, detail.data.email, detail.data.phone].filter(Boolean).join(' · ')}</span>}
        {detail.data.type === 'visit' && <strong>拜访方案</strong>}
        <div className="record-body">{detail.data.content ?? detail.data.notes ?? detail.data.description ?? ''}</div>
        {detail.data.visit_result && <div className="record-body"><strong>拜访结果与会议纪要</strong>
          <div>{detail.data.visit_result}</div></div>}
        <span className="muted">最近更新 {localTime(detail.data.updated_at)}</span>
        {kind === 'activities' && <>
          <strong>关联后续任务</strong>
          {tasks.isPending && <Skeleton active paragraph={{ rows: 1 }} />}
          {tasks.error && <Failure error={tasks.error} retry={() => void tasks.refetch()} />}
          {tasks.data?.items.map((task) => <div key={task.id}>{task.title}
            {' · '}{statuses[String(task.status)]}{task.origin === 'ai' ? ' · AI 审批写回' : ''}</div>)}
          {tasks.data?.items.length === 0 && <span className="muted">暂无关联任务</span>}
          {tasks.data?.next_cursor && <Link to="/tasks">查看全部跟进任务</Link>}
          <strong>活动时间线</strong>
          {timeline.error && <Failure error={timeline.error} retry={() => void timeline.refetch()} />}
          {timeline.data?.items.length === 0 && <span className="muted">暂无操作记录</span>}
          <Timeline className="management-activity-timeline" items={timeline.data?.items.map((event) => ({
            key: event.id, children: <>
              <div>{event.transition ? statuses[event.transition.from] + ' → ' + statuses[event.transition.to]
                : ({ created: '创建活动', updated: '更新记录', archived: '归档' } as Record<string, string>)[event.action] ?? event.action}</div>
              <small className="muted">{localTime(event.created_at)}</small>
            </>,
          }))} />
        </>}
      </Space>}
    </Drawer>
  </>;
}

export function ManagementTeam({ actor }: { actor: User }) {
  const [params, setParams] = useSearchParams();
  const owners = useOwnerOptions(actor);
  const summary = useSummary(actor);
  const [search, setSearch] = useState('');
  const [mode, setMode] = useState('卡片');
  const [start, end] = periodRange('本月', shanghaiToday());
  const performance = usePerformance(actor, start.format('YYYY-MM-DD'), end.format('YYYY-MM-DD'));
  const selection = params.get('member');
  const setSelection = (member: string) => setParams({ member }, { replace: true });
  const team = (owners.data ?? []).filter(({ value }) => value !== actor.id);
  const members = team.filter(({ label }) => label.toLowerCase().includes(search.trim().toLowerCase()));
  const selected = members.find(({ value }) => value === selection) ?? members[0];
  const selectedMemberId = selected?.value ?? '';
  const counts = (id: string) => {
    const goal = Number(performance.data?.goals.find(({ member_id }) => member_id === id)?.amount);
    const actual = sum(performance.data?.closed.filter((deal) => deal.owner_id === id && deal.stage === 'won')
      .map(({ amount }) => Number(amount)) ?? []);
    return {
      customers: summary.data && (summary.data.customers[id] ?? 0),
      opportunities: summary.data && sum(summary.data.deals.filter((deal) => deal.owner_id === id && isOpen(deal))
        .map(({ count }) => count)),
      completion: goal > 0 ? actual * 100 / goal : undefined,
    };
  };
  const tabs: [string, RecordKind][] = [['负责客户', 'customers'], ['联系人', 'contacts'],
    ['销售商机', 'opportunities'], ['销售活动', 'activities'], ['待办任务', 'tasks']];
  const selectedCounts = counts(selectedMemberId);
  return <>
    <Heading title="销售团队"><Segmented options={['卡片', '列表']} value={mode} onChange={setMode} /></Heading>
    {(owners.isPending || summary.isPending) && <Skeleton active />}
    {owners.error && <Failure error={owners.error} retry={() => void owners.refetch()} />}
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {performance.error && <Failure error={performance.error} retry={() => void performance.refetch()} />}
    {owners.data && summary.data && <Metrics items={[
      { label: '直属销售', value: team.length },
      { label: '负责客户', value: sum(team.map(({ value }) => counts(value).customers ?? 0)) },
      { label: '进行中商机', value: sum(team.map(({ value }) => counts(value).opportunities ?? 0)) },
      { label: '团队待办', value: sum(team.map(({ value }) => summary.data?.pending[value] ?? 0)) },
      { label: '逾期任务', value: sum(team.map(({ value }) => summary.data?.overdue[value] ?? 0)) },
    ]} />}
    <div className="management-team">
      <Card title="成员选择">
        <Input aria-label="搜索成员" placeholder="搜索成员" value={search} onChange={(event) => setSearch(event.target.value)} />
        {owners.data && (mode === '卡片' ? <SwipeDeck members={members} selectedMemberId={selectedMemberId}
          onSelect={setSelection} counts={counts} /> : <Table className="management-member-select" size="small" rowKey="value"
            dataSource={members} pagination={{ pageSize: 6 }} columns={[{
              title: '团队成员', render: (_, member) => <Button type={member.value === selectedMemberId ? 'primary' : 'text'}
                aria-pressed={member.value === selectedMemberId} onClick={() => setSelection(member.value)}>{member.label}</Button>,
            }]} />)}
      </Card>
      <Card title={selected?.label ?? '成员概览'}>
        {selected ? <Metrics items={[
          { label: '负责客户', value: selectedCounts.customers ?? '—' },
          { label: '进行中商机', value: selectedCounts.opportunities ?? '—' },
          { label: '待办任务', value: summary.data ? summary.data.pending[selectedMemberId] ?? 0 : '—' },
          { label: '逾期任务', value: summary.data ? summary.data.overdue[selectedMemberId] ?? 0 : '—' },
          { label: '月度目标完成率', value: selectedCounts.completion === undefined
            ? '—' : selectedCounts.completion.toFixed(1) + '%' },
        ]} /> : <Empty description="请选择成员" />}
      </Card>
    </div>
    {selected && <Card>
      <Tabs destroyInactiveTabPane items={[
        ...tabs.map(([label, kind]) => ({ key: kind, label, children: <Records key={selectedMemberId + kind}
          actor={actor} kind={kind} filters={{ [memberFilter[kind]]: selectedMemberId }}
          sync={kind === 'activities' || kind === 'tasks'} /> })),
        { key: 'performance', label: '个人业绩', children: <Statistic title="已赢单商机金额（累计）"
          value={summary.data ? currency.format(sum(summary.data.deals
            .filter((deal) => deal.owner_id === selectedMemberId && deal.stage === 'won')
            .map((deal) => Number(deal.amount)))) : '—'} /> },
        { key: 'ai', label: 'AI 人员分析', children: <Alert type="info" showIcon
          message="成员级 AI 分析待接入" /> },
      ]} />
    </Card>}
  </>;
}

export function ManagementActivities({ actor }: { actor: User }) {
  const [view, setView] = useState('列表');
  const [member, setMember] = useState<string>();
  const [type, setType] = useState<string>();
  const [status, setStatus] = useState<string>();
  const [customer, setCustomer] = useState<string>();
  const [range, setRange] = useState<{ since: string; before: string }>();
  const owners = useOwnerOptions(actor);
  const summary = useSummary(actor);
  const filterFor = (kind: 'tasks' | 'activities') => ({
    ...(member ? { [memberFilter[kind]]: member } : {}),
    ...(type && kind === 'activities' ? { type } : {}),
    ...(status ? { status } : {}),
    ...(customer ? { customer_id: customer } : {}),
    ...(kind === 'activities' ? range : {}),
  });
  const countStatus = (state: string) => sum(summary.data?.activities.filter((row) =>
    row.status === state && (!member || row.owner_id === member)).map(({ count }) => count) ?? []);
  const filters = filterFor(view === '跟进任务' ? 'tasks' : 'activities');
  return <>
    <Heading title="销售活动"><Link to="/tasks">分配和管理任务</Link></Heading>
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {summary.data && <Metrics items={[
      { label: '本周计划拜访', value: member ? summary.data.visits_this_week[member] ?? 0 : sum(Object.values(summary.data.visits_this_week)) },
      { label: '已完成活动（累计）', value: countStatus('done') },
      { label: '进行中活动', value: countStatus('in_progress') },
      { label: '待执行活动', value: countStatus('open') },
      { label: '逾期任务', value: member ? summary.data.overdue[member] ?? 0 : sum(Object.values(summary.data.overdue)) },
    ]} />}
    <div className="toolbar">
      <Segmented options={['列表', '日历', '看板', '跟进任务']} value={view} onChange={setView} />
      <Select aria-label="销售人员" placeholder="全部销售人员" options={owners.data} allowClear
        value={member} onChange={setMember} style={{ minWidth: 155 }} />
      <div className="management-customer-filter"><CustomerSelect value={customer} onChange={setCustomer} clear /></div>
      <Select aria-label="活动状态" placeholder="全部状态" allowClear value={status} onChange={setStatus}
        style={{ minWidth: 145 }} options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} />
      {view !== '跟进任务' && <Select aria-label="活动类型" placeholder="全部活动类型" allowClear
        style={{ minWidth: 155 }} value={type} onChange={setType}
        options={Object.entries(activityTypes).map(([value, label]) => ({ value, label }))} />}
      {view !== '跟进任务' && <DatePicker.RangePicker placeholder={['活动开始日期', '活动结束日期']}
        onChange={(value) => setRange(value?.[0] && value[1] ? {
          since: value[0].format('YYYY-MM-DD') + 'T00:00:00+08:00',
          before: value[1].add(1, 'day').format('YYYY-MM-DD') + 'T00:00:00+08:00',
        } : undefined)} />}
    </div>
    <Card title={view === '跟进任务' ? '跟进任务进度' : view === '日历' ? '活动日历（当前页）' : '拜访与沟通记录'}>
      <Records key={view + JSON.stringify(filters)} actor={actor} kind={view === '跟进任务' ? 'tasks' : 'activities'}
        filters={filters} sync view={view === '跟进任务' ? '看板' : view} />
    </Card>
  </>;
}

export function ManagementPipeline({ actor }: { actor: User }) {
  const owners = useOwnerOptions(actor);
  const [owner, setOwner] = useState<string>();
  return <>
    <Heading title="商机看板"><Link to="/opportunities">管理商机</Link></Heading>
    <div className="toolbar"><Select aria-label="负责人" placeholder="全部负责人" options={owners.data} allowClear
      value={owner} onChange={setOwner} style={{ minWidth: 155 }} /></div>
    <Records key={owner ?? 'all'} actor={actor} kind="opportunities" filters={owner ? { owner_id: owner } : {}} view="看板" />
  </>;
}
