import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, Descriptions, Grid, Result, Space, Spin, Tabs, Tag, Typography } from 'antd';
import { api, ApiError, localTime, Row, User } from '../api/client';
import { Failure } from '../components/Feedback';
import { EntityPage, useOwnerOptions } from './EntityPage';
import type { Kind } from './entityConfig';

export function CustomerDetail({ actor }: { actor: User }) {
  const { id = '' } = useParams();
  const [params] = useSearchParams();
  const sales = useLocation().pathname.startsWith('/sales/');
  const prefix = sales ? '/sales' : '';
  const columns = Grid.useBreakpoint().md ? 2 : 1;
  const customer = useQuery({
    queryKey: ['crm', 'customer', id],
    queryFn: () => api<Row>('/customers/' + id),
    enabled: !!id,
  });
  const owners = useOwnerOptions(actor);
  if (customer.isPending) return <Spin tip="加载客户详情"><div className="loading" /></Spin>;
  if (customer.error instanceof ApiError && customer.error.status === 404) {
    return <Result status="404" title="客户不存在或不可见" extra={<Link to={prefix + '/customers'}>返回客户列表</Link>} />;
  }
  if (customer.error) return <Failure error={customer.error} retry={() => void customer.refetch()} />;
  const row = customer.data;
  const archived = Boolean(row.archived_at);
  const owner = owners.data?.find((option) => option.value === row.owner_id)?.label;
  const manager = actor.role === 'manager';
  const overviewColumns = manager || sales ? 1 : columns;
  const tabs: { key: Kind; label: string }[] = [
    { key: 'contacts', label: '联系人' },
    { key: 'opportunities', label: '商机' },
    { key: 'activities', label: '沟通记录' },
    { key: 'tasks', label: '跟进任务' },
  ];

  const overview = <section className="customer-summary">
    <Descriptions title="客户概况" column={overviewColumns}>
      <Descriptions.Item label="行业">{row.industry || '—'}</Descriptions.Item>
      <Descriptions.Item label="负责人">{owner || String(row.owner_id ?? '—')}</Descriptions.Item>
      <Descriptions.Item label="建立时间">{localTime(row.created_at)}</Descriptions.Item>
      <Descriptions.Item label="最近更新">{localTime(row.updated_at)}</Descriptions.Item>
      <Descriptions.Item label="简介" span={overviewColumns}><Space className="record-body">{row.summary || '—'}</Space></Descriptions.Item>
    </Descriptions>
  </section>;
  const related = (items: typeof tabs) => <Tabs key={params.get('activity') ?? ''}
    defaultActiveKey={params.get('activity') === 'create-visit' && !manager ? 'activities' : undefined}
    items={items.map(({ key, label }) => ({
    key, label, children: <EntityPage key={id + key} kind={key} actor={actor} customerId={id} readOnly={archived} />,
  }))} />;

  return <>
    <div className="page-heading">
      <div>
        <Link to={prefix + '/customers'}>返回客户列表</Link>
        <Typography.Title level={2}>{row.name}</Typography.Title>
        {!sales && <p className="detail-id">客户 ID {row.id}</p>}
      </div>
      {archived ? <Tag>已归档</Tag> : <Space wrap>
        <Link className="ant-btn ant-btn-primary" to={(sales ? '/sales/ai-assistant' : '/workbench') + '?customer_id=' + row.id + '&start=1'}>AI 客户分析</Link>
        <Link to={'/visit-preparation?customer_id=' + row.id}>准备客户拜访</Link>
        <Link to={'/sales-followup?customer_id=' + row.id}>整理会议与跟进</Link>
        <Link to={(sales ? '/sales/ai-assistant' : '/workbench') + '?customer_id=' + row.id}>AI 执行历史</Link>
      </Space>}
    </div>
    {archived && <Alert type="info" showIcon message="客户已归档，历史记录只读。" />}
    {manager || sales ? <div className="management-customer-detail">
      {overview}
      <section><EntityPage kind="activities" actor={actor} customerId={id} readOnly={archived} /></section>
      <section>{related(tabs.filter(({ key }) => key !== 'activities'))}</section>
    </div> : <>{overview}{related(tabs)}</>}
  </>;
}

