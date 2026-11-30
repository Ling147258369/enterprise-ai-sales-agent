import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Drawer, Select, Space, Table, Typography } from 'antd';
import { Link, useSearchParams } from 'react-router-dom';
import { errorText, localTime } from '../api/client';
import { type Approval, actionLabels, approvalLabels, salesApi } from '../api/sales';
import { ApprovalDetail } from '../components/ApprovalDetail';
import { ApprovalBadge, CustomerSelect } from '../components/SalesFields';
import { Failure } from '../components/Feedback';

export function ApprovalCenter() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const identity = params.get('approval_id') ?? '';
  const filters = Object.fromEntries(['status', 'action_type', 'customer_id', 'run_id', 'after'].flatMap((key) => {
    const value = params.get(key);
    return value ? [[key, value]] : [];
  }));
  const list = useQuery({ queryKey: ['ai', 'approvals', filters], queryFn: () => salesApi.approvals(filters) });
  const detail = useQuery({
    queryKey: ['ai', 'approval', identity], queryFn: () => salesApi.approval(identity), enabled: !!identity,
  });
  const mutation = useMutation({
    mutationFn: (operation: () => Promise<Approval>) => operation(),
    onSuccess: (data) => client.setQueryData(['ai', 'approval', data.id], data),
    onSettled: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['ai'] }),
        client.invalidateQueries({ queryKey: ['crm'] }),
      ]);
    },
  });
  function filter(key: string, value?: string) {
    mutation.reset();
    setParams((current) => {
      if (value) current.set(key, value);
      else current.delete(key);
      if (key !== 'after' && key !== 'approval_id') current.delete('after');
      return current;
    });
  }
  const approval = detail.data;
  return <>
    <div className="page-heading">
      <Typography.Title level={2}>审批中心</Typography.Title>
      <Link to="/workbench">AI 销售工作台</Link>
    </div>
    <Card size="small">
      <div className="sales-form-grid sales-actions">
        <Select allowClear aria-label="审批状态" placeholder="全部状态" value={filters.status}
          options={Object.entries(approvalLabels).map(([value, label]) => ({ value, label }))}
          onChange={(value) => filter('status', value)} />
        <Select allowClear aria-label="操作类型" placeholder="全部操作类型" value={filters.action_type}
          options={Object.entries(actionLabels).map(([value, label]) => ({ value, label }))}
          onChange={(value) => filter('action_type', value)} />
        <CustomerSelect value={filters.customer_id} onChange={(value) => filter('customer_id', value)} />
      </div>
      {filters.run_id && <Space wrap className="sales-actions">
        <Link to={'/sales-followup?run_id=' + filters.run_id}>查看来源工作流</Link>
        <Button size="small" onClick={() => filter('run_id')}>清除工作流筛选</Button>
      </Space>}
      {list.error && <Failure error={list.error} retry={() => void list.refetch()} />}
      <Table<Approval> rowKey="id" size="middle" pagination={false} loading={list.isFetching} scroll={{ x: 600 }}
        dataSource={list.data?.items} columns={[
          { title: '操作', render: (_, row) => <Button type="link"
            onClick={() => filter('approval_id', row.id)}>{actionLabels[row.action_type]}</Button> },
          { title: '客户', dataIndex: 'customer_name' },
          { title: '状态', render: (_, row) => <ApprovalBadge status={row.status} /> },
          { title: '创建时间', render: (_, row) => localTime(row.created_at) },
        ]} />
      <Space className="sales-actions">
        {filters.after && <Button onClick={() => filter('after')}>返回最新</Button>}
        {list.data?.next_cursor && <Button onClick={() => filter('after', list.data?.next_cursor ?? undefined)}>更早记录</Button>}
      </Space>
    </Card>
    <Drawer width="min(860px, 100vw)" title="审批详情" open={!!identity} loading={detail.isPending}
      onClose={() => filter('approval_id')}>
      {detail.error && <Failure error={detail.error} retry={() => void detail.refetch()} />}
      {mutation.error && <Alert className="sales-actions" type="error" showIcon message={errorText(mutation.error)} />}
      {approval && <ApprovalDetail key={approval.id + approval.version} approval={approval} busy={mutation.isPending}
        save={(parameters) => mutation.mutate(() => salesApi.editApproval(approval.id, approval.version, parameters))}
        decide={(action, reason) => mutation.mutate(() => salesApi.decide(approval.id, action, {
          version: action === 'approve' && approval.status === 'approved'
            ? approval.reviewed_version ?? approval.version : approval.version,
          ...(action === 'approve' ? { payload_hash: approval.payload_hash } : {}),
          ...(action === 'reject' ? { reason } : {}),
        }))} />}
    </Drawer>
  </>;
}
