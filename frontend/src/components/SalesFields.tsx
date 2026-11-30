import { useState } from 'react';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Select, Space, Tag } from 'antd';
import { isActive, Run, runLabels, stepLabels } from '../api/ai';
import { localTime } from '../api/client';
import { ApprovalStatus, approvalLabels, salesApi } from '../api/sales';
import { Failure } from './Feedback';

export function CustomerSelect({ value, onChange, clear = true }: {
  value?: string; onChange?: (id?: string) => void; clear?: boolean;
}) {
  const [search, setSearch] = useState('');
  const list = useInfiniteQuery({
    queryKey: ['crm', 'sales-customer-options', search], initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => salesApi.customers(search, pageParam),
    getNextPageParam: (last) => last.next_cursor,
  });
  const candidates = list.data?.pages.flatMap((page) => page.items) ?? [];
  const selected = useQuery({
    queryKey: ['crm', 'sales-customer-option', value], queryFn: () => salesApi.customer(value ?? ''),
    enabled: !!value && !candidates.some((item) => item.id === value),
  });
  const rows = [...candidates, ...(selected.data ? [selected.data] : [])];
  const options = [...new Map(rows.filter((row) => !row.archived_at).map((row) => [row.id, {
    value: row.id, label: [row.name, row.industry, row.id.slice(0, 8)].filter(Boolean).join(' · '),
  }])).values()];
  return <div>
    <Select aria-label="客户" value={value} onChange={onChange} loading={list.isFetching} showSearch
      onSearch={setSearch} filterOption={false} options={options} allowClear={clear} placeholder="搜索客户名称"
      onPopupScroll={(event) => {
        const node = event.currentTarget;
        if (list.hasNextPage && !list.isFetchingNextPage && node.scrollHeight - node.scrollTop - node.clientHeight < 48) {
          void list.fetchNextPage();
        }
      }}
      style={{ width: '100%' }} />
    {list.error && <Failure error={list.error} retry={() => void list.refetch()} />}
    {selected.error && <Failure error={selected.error} />}
  </div>;
}

export function RelatedSelect({ customer, kind, value, onChange }: {
  customer?: string; kind: 'opportunities' | 'activities'; value?: string; onChange?: (id?: string) => void;
}) {
  const isOpportunity = kind === 'opportunities';
  const list = useInfiniteQuery({
    queryKey: ['crm', 'workflow-related', kind, customer], enabled: !!customer,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => salesApi.related(kind, customer ?? '', pageParam),
    getNextPageParam: (last) => last.next_cursor,
  });
  const options = (list.data?.pages ?? []).flatMap((page) => page.items.map((item) => ({
    value: item.id, label: isOpportunity ? String(item.title)
      : localTime(item.occurred_at) + ' · ' + String(item.visit_result ?? item.content).slice(0, 70),
    disabled: !isOpportunity && item.type === 'visit' && !item.visit_result,
  })));
  return <>
    <Select aria-label={isOpportunity ? '关联商机' : '沟通记录'} disabled={!customer} value={value} onChange={onChange}
      allowClear={isOpportunity} showSearch optionFilterProp="label" options={options} loading={list.isFetching}
      onPopupScroll={(event) => {
        const node = event.currentTarget;
        if (list.hasNextPage && !list.isFetchingNextPage && node.scrollHeight - node.scrollTop - node.clientHeight < 48) {
          void list.fetchNextPage();
        }
      }} />
    {list.error && <Failure error={list.error} retry={() => void list.refetch()} />}
  </>;
}

export function RunBadge({ run }: { run: Run }) {
  return <Space wrap aria-live="polite">
    <Tag color={run.status === 'failed' ? 'error' : isActive(run) ? 'processing'
      : run.status === 'awaiting_approval' ? 'gold' : 'default'}>{runLabels[run.status]}</Tag>
    {isActive(run) && run.step && stepLabels[run.step]}
  </Space>;
}

const approvalColors: Partial<Record<ApprovalStatus, string>> = {
  pending: 'gold', approved: 'processing', executing: 'processing', executed: 'success', failed: 'error',
};

export function ApprovalBadge({ status }: { status: ApprovalStatus }) {
  return <Tag color={approvalColors[status]}>{approvalLabels[status]}</Tag>;
}
