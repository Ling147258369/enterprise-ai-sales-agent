import { useState } from 'react';
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Select, Tag } from 'antd';
import { Link } from 'react-router-dom';
import { api, stages, type Page, type Row } from '../api/client';
import { Failure } from '../components/Feedback';
import { availableTransitions } from './entityConfig';
import { localDay, money } from './SalesDashboard';

function DealLane({ stage, filters, moving, drop, select }: {
  stage: string; filters: Record<string, string>; moving?: Row; drop: (row: Row, stage: string) => void;
  select: (row?: Row) => void;
}) {
  const [dragOver, setDragOver] = useState(false);
  const params = new URLSearchParams({ ...filters, stage, limit: '15' }).toString();
  const query = useInfiniteQuery({
    queryKey: ['crm', 'sales-pipeline', params], initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api<Page>('/opportunities?' + params + (pageParam ? '&cursor=' + encodeURIComponent(pageParam) : '')),
    getNextPageParam: (page) => page.next_cursor,
  });
  const canDrop = moving && availableTransitions('opportunities', String(moving.stage), false).includes(stage)
    && !['won', 'lost'].includes(stage);
  const rows = query.data?.pages.flatMap((page) => page.items) ?? [];
  return <section className="sales-lane" aria-label={stages[stage]} data-over={dragOver} onDragOver={(event) => {
    if (canDrop) { event.preventDefault(); setDragOver(true); }
  }} onDragLeave={(event) => {
    if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragOver(false);
  }} onDrop={(event) => {
    event.preventDefault();
    setDragOver(false);
    if (canDrop && moving) drop(moving, stage);
  }}>
    <h3>{stages[stage]}</h3>
    {query.error && <Failure error={query.error} retry={() => void query.refetch()} />}
    {query.isPending && <span role="status">加载中…</span>}
    {!query.isPending && !rows.length && !query.error && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无商机" />}
    {rows.map((row) => <DealCard key={row.id} row={row} select={select} drop={drop} />)}
    {query.hasNextPage && <Button block type="text" loading={query.isFetchingNextPage}
      onClick={() => void query.fetchNextPage()}>加载更多</Button>}
  </section>;
}

function DealCard({ row, select, drop }: { row: Row; select: (row?: Row) => void; drop: (row: Row, stage: string) => void }) {
  const customer = useQuery({ queryKey: ['crm', 'customer', row.customer_id],
    queryFn: () => api<Row>('/customers/' + row.customer_id) });
  const stage = String(row.stage);
  const next = availableTransitions('opportunities', stage, false);
  const risky = Boolean(row.expected_close_date) && String(row.expected_close_date) < localDay().format('YYYY-MM-DD')
    && !['won', 'lost'].includes(stage);
  return <article className="sales-deal-card" draggable={next.length > 0}
    onDragStart={(event) => { event.dataTransfer.setData('text/plain', row.id); event.dataTransfer.effectAllowed = 'move'; select(row); }}
    onDragEnd={() => select()}>
    <Link to={'?view=board&focus=' + row.id}>{row.title}</Link>
    <span>{customer.data?.name ?? '—'}</span>
    <strong>{money(Number(row.amount))}</strong>
    <span>{row.expected_close_date ?? '未定成交日期'} {risky && <Tag color="orange">逾期</Tag>}</span>
    {next.length > 0 && <Select aria-label={'变更 ' + row.title + ' 的阶段'} placeholder="变更阶段" size="small"
      options={next.map((value) => ({ value, label: stages[value] }))} onChange={(value) => drop(row, value)} />}
  </article>;
}

export function SalesPipeline({ filters, confirm }: {
  filters: Record<string, string>; confirm: (row: Row, stage: string) => void;
}) {
  const [moving, setMoving] = useState<Row>();
  const [final, setFinal] = useState<'won' | 'lost'>();
  const [error, setError] = useState<unknown>();
  const cache = useQueryClient();
  const move = async (row: Row, stage: string) => {
    setMoving(undefined);
    setError(undefined);
    const order = Object.keys(stages);
    if (['won', 'lost'].includes(stage) || order.indexOf(stage) < order.indexOf(String(row.stage))) {
      confirm(row, stage);
      return;
    }
    try {
      await api('/opportunities/' + row.id + '/stage', 'PATCH', { stage, version: row.version });
      await cache.invalidateQueries({ queryKey: ['crm'] });
    } catch (cause) {
      setError(cause);
      await cache.invalidateQueries({ queryKey: ['crm', 'sales-pipeline'] });
    }
  };
  const { stage: selectedStage, ...otherFilters } = filters;
  const activeStages = Object.keys(stages).filter((stage) => !['won', 'lost'].includes(stage));
  const visible = selectedStage ? [selectedStage] : final ? [final] : activeStages;
  return <>
    {error !== undefined && <Failure error={error} />}
    {!selectedStage && <Select placeholder="进行中商机" aria-label="查看结束状态" allowClear value={final}
      onChange={setFinal} options={[{ value: 'won', label: stages.won }, { value: 'lost', label: stages.lost }]} />}
    <div className="sales-pipeline">{visible.map((stage) => <DealLane key={stage} stage={stage} filters={otherFilters}
      moving={moving} select={setMoving} drop={(row, target) => void move(row, target)} />)}</div>
  </>;
}
