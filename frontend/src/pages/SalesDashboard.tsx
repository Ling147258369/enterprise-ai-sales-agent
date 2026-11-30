import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Card, DatePicker, Empty, Progress, Segmented, Skeleton, Space, Tag, Timeline, Tooltip } from 'antd';
import { CalendarOutlined, CheckSquareOutlined, ExperimentOutlined, FundOutlined, InfoCircleOutlined, PlusOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import dayjs, { type Dayjs } from 'dayjs';
import { api, localTime, stages, type Row, type User } from '../api/client';
import { Failure } from '../components/Feedback';
import { glassTilt } from '../components/glassTilt';
import { activityTypes } from './entityConfig';

type Deal = { stage: string; count: number; amount: string };
type SalesSummary = {
  customers: number; new_customers: number; industries: string[]; deals: Deal[];
  task_counts: Record<'today' | 'pending' | 'overdue' | 'in_progress' | 'done', number>;
  visit_counts: Record<'week' | 'open' | 'done' | 'in_progress', number>;
  today_tasks: Row[]; overdue_tasks: Row[]; upcoming_tasks: Row[]; completed_tasks: Row[];
  today_visits: Row[]; recent_activities: Row[]; recent_deals: Row[]; risk_deals: Row[];
};
type Performance = { closed: (Deal & { date: string })[]; goals: { month: string; amount: string }[]; history: Row[] };
export const money = (amount: number) => new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' }).format(amount);
const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
export const isOpenDeal = (deal: Deal) => !['won', 'lost'].includes(deal.stage);
export const localDay = () => dayjs(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()));

export function useSalesSummary(actor: User, enabled = true) {
  return useQuery({ queryKey: ['crm', 'sales-summary', actor.id], queryFn: () => api<SalesSummary>('/sales/summary'), enabled });
}

function usePerformance(actor: User, start: Dayjs, end: Dayjs) {
  const params = new URLSearchParams({ start: start.format('YYYY-MM-DD'), end: end.format('YYYY-MM-DD') }).toString();
  return useQuery({ queryKey: ['crm', 'sales-performance', actor.id, params],
    queryFn: () => api<Performance>('/sales/performance?' + params) });
}

export function SalesMetrics({ items }: { items: [string, number | string, string?][] }) {
  return <div className="sales-kpis">{items.map(([label, value, href]) => {
    const contents = <><span>{label}</span><strong key={value}>{value}</strong></>;
    return href
      ? <Link className="glass-panel glass-tilt" {...glassTilt} key={label} to={href}>{contents}</Link>
      : <div className="glass-panel glass-tilt" {...glassTilt} key={label}>{contents}</div>;
  })}</div>;
}

function recordHref(kind: string, row: Row) {
  return '/sales/' + kind + '?focus=' + row.id;
}

function RecordsList({ rows, kind, dateField }: { rows: Row[]; kind: 'tasks' | 'activities' | 'opportunities'; dateField?: string }) {
  return rows.length ? <ul className="sales-records">{rows.map((row) => <li key={row.id}>
    <Link to={recordHref(kind, row)}>{row.title || activityTypes[row.type as keyof typeof activityTypes]}</Link>
    {dateField && <time>{localTime(row[dateField])}</time>}
  </li>)}</ul> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无记录" />;
}

export function SalesDashboard({ actor }: { actor: User }) {
  const today = localDay();
  const month = today.startOf('month');
  const summary = useSalesSummary(actor);
  const performance = usePerformance(actor, month, month.add(1, 'month'));
  const snapshot = summary.data;
  const wins = sum(performance.data?.closed.filter(({ stage }) => stage === 'won').map((row) => Number(row.amount)) ?? []);
  const goal = Number(performance.data?.goals[0]?.amount);
  const heading = today.format('YYYY年M月D日');
  return <div className="sales-view">
    <header className="sales-page-heading">
      <div><time dateTime={today.format('YYYY-MM-DD')}>{heading}</time><h1>{actor.display_name}，你好</h1></div>
      <Link className="ant-btn ant-btn-default" to="/sales/ai-assistant"><ExperimentOutlined /> AI 销售助手</Link>
    </header>
    <div className="sales-quick-actions">
      <Link to="/sales/customers?create=1"><PlusOutlined /> 创建客户</Link>
      <Link to="/sales/opportunities?create=1"><FundOutlined /> 创建商机</Link>
      <Link to="/sales/activities?create=visit"><CalendarOutlined /> 创建拜访</Link>
      <Link to="/sales/tasks?create=1"><CheckSquareOutlined /> 创建任务</Link>
    </div>
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {performance.error && <Failure error={performance.error} retry={() => void performance.refetch()} />}
    {summary.isPending && <Skeleton active />}
    {snapshot && <>
      <SalesMetrics items={[
        ['本月赢单额', performance.data ? money(wins) : '—', '/sales/performance'],
        ['个人目标完成率', goal > 0 ? (100 * wins / goal).toFixed(1) + '%' : '—', '/sales/performance'],
        ['我的客户', snapshot.customers, '/sales/customers'],
        ['进行中商机', sum(snapshot.deals.filter(isOpenDeal).map(({ count }) => count)), '/sales/opportunities?view=board'],
      ]} />
      <div className="sales-dashboard-grid">
        <div className="sales-stack">
          <Card title="今日待办" extra={<Link to="/sales/tasks?scope=今天">查看全部</Link>}>
            <RecordsList rows={snapshot.today_tasks} kind="tasks" dateField="due_at" />
          </Card>
          <Card title="今日拜访" extra={<Link to="/sales/activities?view=calendar">日历</Link>}>
            <RecordsList rows={snapshot.today_visits} kind="activities" dateField="occurred_at" />
          </Card>
          <Card title="即将到期"><RecordsList rows={snapshot.upcoming_tasks} kind="tasks" dateField="due_at" /></Card>
        </div>
        <div className="sales-stack">
          <Card className="glass-tilt" {...glassTilt} title="优先处理" extra={<Space>
            <Link to={'/sales/ai-assistant?' + new URLSearchParams({ focus_mode: 'today', question: '根据今日任务、拜访和逾期事项安排工作优先级' })}>AI 今日计划</Link>
            <Tooltip title="从真实截止时间和预计成交日计算"><span tabIndex={0} aria-label="优先处理计算口径"><InfoCircleOutlined /></span></Tooltip>
          </Space>}>
            <h3>逾期任务</h3><RecordsList rows={snapshot.overdue_tasks} kind="tasks" dateField="due_at" />
            <h3>商机风险</h3><RecordsList rows={snapshot.risk_deals} kind="opportunities" />
          </Card>
          <Card title="最近动态" extra={<Link to={'/sales/ai-assistant?' + new URLSearchParams({
            focus_mode: 'yesterday', question: '总结昨天已完成的沟通和任务',
          })}>AI 昨日复盘</Link>}><Timeline items={[
            ...snapshot.recent_activities.map((row) => ({ row, kind: 'activities', moment: row.updated_at })),
            ...snapshot.recent_deals.map((row) => ({ row, kind: 'opportunities', moment: row.created_at })),
            ...snapshot.completed_tasks.map((row) => ({ row, kind: 'tasks', moment: row.updated_at })),
          ].sort((a, b) => String(b.moment).localeCompare(String(a.moment))).slice(0, 6).map(({ row, kind, moment }) => ({
            key: row.id, children: <><Link to={recordHref(kind, row)}>{row.title || '客户沟通'}</Link><br />
              <time>{localTime(moment)}</time></>,
          }))} /></Card>
        </div>
      </div>
    </>}
  </div>;
}

export function SalesPerformance({ actor }: { actor: User }) {
  const [period, setPeriod] = useState('本月');
  const [custom, setCustom] = useState<[Dayjs, Dayjs]>();
  const today = localDay();
  const month = today.startOf('month');
  const quarter = month.subtract(month.month() % 3, 'month');
  const [start, end] = period === '本季度' ? [quarter, quarter.add(3, 'month')]
    : period === '本年度' ? [today.startOf('year'), today.startOf('year').add(1, 'year')]
      : period === '自定义' && custom ? custom : [month, month.add(1, 'month')];
  const summary = useSalesSummary(actor);
  const result = usePerformance(actor, start, end);
  const snapshot = result.data;
  const wins = snapshot?.closed.filter(({ stage }) => stage === 'won') ?? [];
  const won = sum(wins.map(({ amount }) => Number(amount)));
  const count = sum(wins.map(({ count }) => count));
  const lost = sum(snapshot?.closed.filter(({ stage }) => stage === 'lost').map(({ count }) => count) ?? []);
  const goal = start.date() === 1 && end.date() === 1 && snapshot?.goals.length === end.diff(start, 'month')
    ? sum(snapshot.goals.map(({ amount }) => Number(amount))) : undefined;
  const completion = goal && goal > 0 ? won / goal * 100 : undefined;
  const pipeline = summary.data?.deals ?? [];
  const maxStage = Math.max(1, ...pipeline.map(({ count }) => count));
  const monthly = new Map<string, number>();
  for (const row of wins) {
    const bucket = row.date.slice(0, 7);
    monthly.set(bucket, (monthly.get(bucket) ?? 0) + Number(row.amount));
  }
  const maxRevenue = Math.max(1, ...monthly.values());
  return <div className="sales-view">
    <header className="sales-page-heading"><h1>个人业绩</h1>
      <Space wrap><Link className="ant-btn ant-btn-default" to="/sales/opportunities?view=board">查看商机</Link>
        <Link className="ant-btn ant-btn-default" to={'/sales/ai-assistant?' + new URLSearchParams({
          focus_mode: 'performance', question: '根据个人当前商机，分析推进风险并建议下一步',
        })}>AI 商机复盘</Link></Space>
    </header>
    <Space wrap>
      <Segmented options={['本月', '本季度', '本年度', '自定义']} value={period} onChange={setPeriod} />
      {period === '自定义' && <DatePicker.RangePicker value={custom ? [custom[0], custom[1].subtract(1, 'day')] : undefined}
        onChange={(range) => setCustom(range?.[0] && range[1] ? [range[0], range[1].add(1, 'day')] : undefined)} />}
    </Space>
    {result.error && <Failure error={result.error} retry={() => void result.refetch()} />}
    {summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {result.isPending && <Skeleton active />}
    {snapshot && <>
      <SalesMetrics items={[[ '实际赢单额', money(won)], ['销售目标', goal === undefined ? '—' : money(goal)],
        ['目标完成率', completion === undefined ? '—' : completion.toFixed(1) + '%'], ['赢单数', count]]} />
      {completion !== undefined && <Progress percent={Math.min(100, completion)}
        format={() => completion.toFixed(1) + '%'} aria-label="目标完成率" />}
      <div className="sales-dashboard-grid">
        <Card title="月度成交趋势">{monthly.size ? [...monthly].map(([date, value]) => <div className="sales-chart-row" key={date}>
          <span>{date}</span><Progress percent={100 * value / maxRevenue} showInfo={false} /><strong>{money(value)}</strong>
        </div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该时段暂无已审计的赢单" />}</Card>
        <Card title="当前商机阶段">{Object.entries(stages).map(([key, title]) => {
          const value = pipeline.find((entry) => entry.stage === key)?.count ?? 0;
          return <div className="sales-chart-row" key={key}><Link to={'/sales/opportunities?stage=' + key}>{title}</Link>
            <Progress percent={100 * value / maxStage} showInfo={false} />{value}</div>;
        })}</Card>
        <Card title="成交记录" extra={<Space><Tag color="green">赢单 {count}</Tag><Tag>输单 {lost}</Tag></Space>}>
          <RecordsList rows={snapshot.history} kind="opportunities" />
        </Card>
        <Card title="重点商机"><RecordsList rows={summary.data?.risk_deals ?? []} kind="opportunities" /></Card>
      </div>
    </>}
  </div>;
}
