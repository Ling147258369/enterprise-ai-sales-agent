import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, DatePicker, Drawer, Empty, Input, InputNumber, Modal, Segmented, Select, Skeleton, Space, Table, Tag, Timeline, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { api, ApiError, localTime, Page, Row, stages, statuses, User } from '../api/client';
import { Failure } from '../components/Feedback';
import { EntityEditor, TransitionEditor } from './EntityEditor';
import { activityTypes, availableTransitions, Kind, labels, options, roles, stageOptions, statusOptions } from './entityConfig';
import { SalesMetrics, isOpenDeal, money, useSalesSummary } from './SalesDashboard';
import { SalesPipeline } from './SalesPipeline';
import { SalesRecordDrawer } from './SalesRecords';

type Props = { kind: Kind; actor: User; customerId?: string; readOnly?: boolean };
type Dialog = { type: 'edit'; row?: Row } | { type: 'transition' | 'archive' | 'activation'; row: Row; target?: string };
export type OwnerOptions = { items: { id: string; display_name: string }[] };

export function useOwnerOptions(actor: User) {
  return useQuery({
    queryKey: ['crm', 'owners', actor.id],
    enabled: actor.role !== 'admin',
    queryFn: async () => {
      const result = await api<OwnerOptions>('/customers/owner-options');
      return result.items.map(({ id, display_name }) => ({ value: id, label: display_name }));
    },
  });
}

function CustomerLink({ id }: { id: string }) {
  const customer = useQuery({
    queryKey: ['crm', 'customer', id],
    queryFn: () => api<Row>('/customers/' + id),
    staleTime: 15_000,
  });
  return <Link to={'/customers/' + id} title={id}>{customer.data?.name || id.slice(0, 8)}</Link>;
}

export function EntityPage(props: Props) {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const personal = location.pathname.startsWith('/sales/') && props.actor.role === 'sales';
  const stage = props.kind === 'opportunities' ? params.get('stage') : null;
  const search = props.kind === 'opportunities' ? params.get('q') : null;
  const focus = (personal || props.actor.role === 'manager') && props.kind === 'opportunities' && !props.customerId
    ? params.get('focus') : null;
  const risk = props.kind === 'opportunities' ? params.get('risk') : null;
  const owner = props.kind === 'opportunities' ? params.get('owner_id') : null;
  const plan = props.kind === 'activities' && props.customerId && !props.readOnly && params.get('activity') === 'create-visit'
    && typeof location.state?.visitPlan === 'string' ? String(location.state.visitPlan).slice(0, 30000) : undefined;
  const initialFilters: Record<string, string> = {};
  if (stage && Object.hasOwn(stages, stage)) initialFilters.stage = stage;
  if (search) initialFilters.q = search;
  if (risk === 'true') initialFilters.risk = risk;
  if (owner) initialFilters.owner_id = owner;
  for (const key of ['min_amount', 'max_amount']) {
    const amount = props.kind === 'opportunities' ? params.get(key) : null;
    if (amount) initialFilters[key] = amount;
  }
  // List controls must reset when React Router reuses this element for another entity.
  return <>
    <EntityList key={props.kind + (props.customerId ?? '') + JSON.stringify(initialFilters) + (plan ? location.key : '')}
      {...props} initialFilters={initialFilters} visitPlan={plan} personal={personal} />
    {focus && (personal ? <SalesRecordDrawer actor={props.actor} kind="opportunities" id={focus} key={focus}
      close={() => setParams((current) => { const next = new URLSearchParams(current); next.delete('focus'); return next; })} />
      : <OpportunityDetail actor={props.actor} id={focus} onClose={() => setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete('focus');
      return next;
    })} />)}
  </>;
}

function OpportunityDetail({ actor, id, onClose }: { actor: User; id: string; onClose: () => void }) {
  const detail = useQuery({ queryKey: ['crm', 'opportunity', actor.id, id],
    queryFn: () => api<Row>('/opportunities/' + encodeURIComponent(id)) });
  const row = detail.data;
  return <Drawer title={row?.title ?? '商机详情'} open onClose={onClose}>
    {detail.isPending && <Skeleton active />}
    {detail.error && <Failure error={detail.error} retry={() => void detail.refetch()} />}
    {row && <Space direction="vertical">
      <CustomerLink id={String(row.customer_id)} />
      <Tag>{stages[String(row.stage)]}</Tag>
      <span>商机金额 ¥{row.amount}</span>
      <span>预计成交 {row.expected_close_date ?? '—'}</span>
      <span>最近更新 {localTime(row.updated_at)}</span>
      <div className="record-body">{row.notes}</div>
      <Link to={'/workbench?' + new URLSearchParams({ customer_id: String(row.customer_id) })}>分析关联客户及商机</Link>
    </Space>}
  </Drawer>;
}

function EntityList({ kind, actor, customerId, readOnly, initialFilters, visitPlan, personal }: Props & {
  initialFilters: Record<string, string>; visitPlan?: string; personal: boolean;
}) {
  const [params, setParams] = useSearchParams();
  const create = personal && !customerId && params.get('create') === '1';
  const view = params.get('view') ?? 'list';
  const pipeline = personal && !customerId && kind === 'opportunities' && view === 'board';
  const cards = personal && !customerId && kind === 'customers' && view === 'cards';
  const summary = useSalesSummary(actor, personal && !customerId);
  const [filters, setFilters] = useState(initialFilters);
  const [cursors, setCursors] = useState<string[]>([]);
  const [dialog, setDialog] = useState<Dialog | undefined>(() => visitPlan ? { type: 'edit' } : undefined);
  const [prefill, setPrefill] = useState(visitPlan);
  const [busy, setBusy] = useState(false);
  const [operationError, setOperationError] = useState<unknown>();
  const [notice, setNotice] = useState('');
  const cache = useQueryClient();
  const owners = useOwnerOptions(actor);
  const namedOwner = (value: Row[string]) =>
    owners.data?.find((option) => option.value === value)?.label ?? (value ? String(value).slice(0, 8) : '—');

  const path = kind === 'contacts' ? '/customers/' + customerId + '/contacts' : '/' + kind;
  const cursor = cursors.at(-1);
  const query = new URLSearchParams({ limit: '20', ...filters });
  if (cursor) query.set('cursor', cursor);
  if (customerId && kind !== 'contacts') query.set('customer_id', customerId);
  const search = query.toString();
  const records = useQuery({
    queryKey: ['crm', 'records', path, search],
    queryFn: () => api<Page>(path + '?' + search),
    enabled: !pipeline,
  });
  const rows = records.data?.items ?? [];
  const title = labels[kind];
  const nameField = kind === 'customers' || kind === 'contacts' ? 'name' : kind === 'users' ? 'display_name' : 'title';

  function filter(key: string, value?: string) {
    setFilters((previous) => {
      const next = { ...previous };
      if (value?.trim()) next[key] = value.trim();
      else delete next[key];
      return next;
    });
    setCursors([]);
  }
  function open(next: Dialog) {
    setPrefill(undefined);
    setDialog(next);
    setOperationError(undefined);
  }
  async function saved(message: string) {
    setDialog(undefined);
    if (create) clearCreate();
    setNotice(message);
    await cache.invalidateQueries({ queryKey: ['crm'] });
  }
  function clearCreate() {
    setParams((current) => { const next = new URLSearchParams(current); next.delete('create'); return next; }, { replace: true });
  }
  async function confirm() {
    if (!dialog || (dialog.type !== 'archive' && dialog.type !== 'activation')) return;
    setBusy(true);
    setOperationError(undefined);
    try {
      if (dialog.type === 'archive') {
        await api('/' + kind + '/' + dialog.row.id, 'DELETE', { version: dialog.row.version });
        await saved(title.record + '已归档');
      } else {
        await api('/users/' + dialog.row.id, 'PATCH', { version: dialog.row.version, is_active: !dialog.row.is_active });
        await saved(dialog.row.is_active ? '用户已停用' : '用户已启用');
      }
    } catch (error) {
      setOperationError(error);
      if (error instanceof ApiError && error.code === 'VERSION_CONFLICT') void records.refetch();
    } finally {
      setBusy(false);
    }
  }

  function actions(row: Row) {
    if (readOnly || row.archived_at || (kind === 'activities' && row.created_by !== actor.id)) return null;
    const terminalTask = kind === 'tasks' && (row.status === 'done' || row.status === 'cancelled');
    const transitionField = kind === 'opportunities' ? 'stage' : 'status';
    const canTransition = (kind === 'tasks' || kind === 'opportunities' || (kind === 'activities' && row.type === 'visit'))
      && availableTransitions(kind, String(row[transitionField]), actor.role === 'manager').length > 0;
    return <Space size={4} wrap>
      {!terminalTask && <Button type="link" size="small" onClick={() => open({ type: 'edit', row })}>编辑</Button>}
      {canTransition && <Button type="link" size="small" onClick={() => open({ type: 'transition', row })}>
        {transitionField === 'status' ? '更新状态' : '变更阶段'}
      </Button>}
      {kind === 'users'
        ? <Button type="link" size="small" danger={!!row.is_active} disabled={row.id === actor.id && !!row.is_active} onClick={() => open({ type: 'activation', row })}>{row.is_active ? '停用' : '启用'}</Button>
        : <Button type="link" size="small" danger onClick={() => open({ type: 'archive', row })}>归档</Button>}
    </Space>;
  }

  const columns: ColumnsType<Row> = [{
    title: kind === 'users' ? '用户' : title.record + '名称',
    dataIndex: nameField,
    render: (value, row) => kind === 'customers'
      ? <><Link to={(personal ? '/sales' : '') + '/customers/' + row.id}>{value}</Link>
        {!personal && <div className="detail-id">{row.id.slice(0, 8)}</div>}</>
      : kind === 'opportunities' && (personal || actor.role === 'manager') && !customerId
        ? <Link to={(personal ? '/sales' : '') + '/opportunities?' + new URLSearchParams({ ...filters, focus: row.id })}>{value}</Link>
        : kind === 'contacts' && personal
          ? <Link to={'/sales/ai-assistant?' + new URLSearchParams({ entity: 'contacts', entity_id: row.id })}>{value}</Link>
          : <Typography.Text strong>{value}</Typography.Text>,
  }];
  if (kind === 'customers') columns.push(
    { title: '行业', dataIndex: 'industry', render: (value) => value || '—' },
    { title: '负责人', dataIndex: 'owner_id', render: namedOwner },
    { title: '最近更新', dataIndex: 'updated_at', render: localTime },
  );
  if (kind === 'contacts') columns.push(
    { title: '职务', dataIndex: 'title', render: (value) => value || '—' },
    { title: '邮箱', dataIndex: 'email', render: (value) => value ? <a href={'mailto:' + value}>{value}</a> : '—' },
    { title: '电话', dataIndex: 'phone', render: (value) => value || '—' },
  );
  if ((kind === 'opportunities' || kind === 'tasks') && !customerId) columns.push({
    title: '所属客户', dataIndex: 'customer_id', render: (value: string) => <CustomerLink id={value} />,
  });
  if (kind === 'opportunities') columns.push(
    { title: '阶段', dataIndex: 'stage', render: (value) => <Tag color={value === 'won' ? 'green' : 'blue'}>{stages[value] ?? value}</Tag> },
    { title: '金额（CNY）', dataIndex: 'amount', align: 'right' },
    { title: '负责人', dataIndex: 'owner_id', render: namedOwner },
    { title: '预计成交', dataIndex: 'expected_close_date', render: (value) => value || '—' },
  );
  if (kind === 'tasks') columns.push(
    { title: '状态', dataIndex: 'status', render: (value) => <Tag color={value === 'done' ? 'green' : 'blue'}>{statuses[value] ?? value}</Tag> },
    { title: '负责人', dataIndex: 'assignee_id', render: namedOwner },
    { title: '截止时间', dataIndex: 'due_at', render: localTime },
  );
  if (kind === 'users') columns.push(
    { title: '邮箱', dataIndex: 'email' },
    { title: '角色', dataIndex: 'role', render: (value: keyof typeof roles) => <Tag color="blue">{roles[value]}</Tag> },
    { title: '状态', dataIndex: 'is_active', render: (value) => <Tag color={value ? 'green' : 'default'}>{value ? '启用' : '停用'}</Tag> },
  );
  if (!readOnly) columns.push({ title: '操作', key: 'actions', render: (_, row) => actions(row) });

  return <>
    <div className={personal && !customerId ? 'sales-page-heading' : 'page-heading'}>
      <div>
        {personal && !customerId ? <h1>{kind === 'customers' ? '我的客户' : '我的商机'}</h1>
          : <Typography.Title level={customerId ? 4 : 2}>{title.title}</Typography.Title>}
        {!personal && <div className="muted">{title.description}</div>}
      </div>
      {!readOnly && <Button type="primary" onClick={() => open({ type: 'edit' })}>新建{title.record}</Button>}
    </div>
    {personal && !customerId && summary.error && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {personal && !customerId && summary.data && <SalesMetrics items={kind === 'customers' ? [
      ['我的客户', summary.data.customers], ['本月新增', summary.data.new_customers],
    ] : [
      ['商机总金额', money(summary.data.deals.reduce((total, deal) => total + Number(deal.amount), 0))],
      ['进行中商机', summary.data.deals.filter(isOpenDeal).reduce((total, deal) => total + deal.count, 0)],
      ['累计赢单', summary.data.deals.find((deal) => deal.stage === 'won')?.count ?? 0],
    ]} />}
    {notice && <Alert type="success" showIcon message={notice} closable onClose={() => setNotice('')} />}
    <section className="table-card">
      <div className="toolbar">
        {kind === 'customers' && <Input.Search aria-label="搜索客户名称" placeholder="搜索客户名称" allowClear maxLength={200} onSearch={(value) => filter('q', value)} style={{ maxWidth: 280 }} />}
        {personal && !customerId && <Segmented value={view} options={[
          { label: '列表', value: 'list' }, { label: kind === 'customers' ? '卡片' : '看板', value: kind === 'customers' ? 'cards' : 'board' },
        ]} onChange={(value) => setParams((current) => { const next = new URLSearchParams(current); next.set('view', value); return next; })} />}
        {personal && kind === 'customers' && <Select aria-label="筛选行业" placeholder="全部行业" allowClear
          options={summary.data?.industries.map((value) => ({ value, label: value }))} onChange={(value) => filter('industry', value)} />}
        {kind === 'opportunities' && <>
          {actor.role === 'manager' && !customerId && <Link to="/management/pipeline">打开商机看板</Link>}
          <Input.Search aria-label="搜索商机" placeholder="搜索商机" defaultValue={initialFilters.q}
            onSearch={(value) => filter('q', value)} style={{ width: 220 }} />
          <Select aria-label="筛选销售阶段" placeholder="全部阶段" allowClear value={filters.stage}
            options={stageOptions} onChange={(value) => filter('stage', value)} style={{ minWidth: 160 }} />
          {actor.role === 'manager' && <Select aria-label="商机风险" placeholder="全部风险" allowClear value={filters.risk}
            options={[{ label: '预计成交日期已过', value: 'true' }]} onChange={(value) => filter('risk', value)}
            style={{ minWidth: 180 }} />}
          {(actor.role === 'manager' || personal) && <Space.Compact>
            <InputNumber<string> aria-label="最低商机金额" placeholder="最低金额" min="0" stringMode precision={2}
              value={filters.min_amount ?? null} onChange={(value) => filter('min_amount', value ?? undefined)} />
            <InputNumber<string> aria-label="最高商机金额" placeholder="最高金额" min="0" stringMode precision={2}
              value={filters.max_amount ?? null} onChange={(value) => filter('max_amount', value ?? undefined)} />
          </Space.Compact>}
          {personal && <DatePicker.RangePicker placeholder={['预计成交从', '预计成交至']} onChange={(range) => {
            filter('expected_from', range?.[0]?.format('YYYY-MM-DD'));
            filter('expected_to', range?.[1]?.format('YYYY-MM-DD'));
          }} />}
        </>}
        {kind === 'tasks' && <Select aria-label="筛选任务状态" placeholder="全部状态" allowClear options={statusOptions} onChange={(value) => filter('status', value)} style={{ minWidth: 160 }} />}
        {kind === 'activities' && <Select aria-label="筛选沟通类型" placeholder="全部类型" allowClear options={options(activityTypes)} onChange={(value) => filter('type', value)} style={{ minWidth: 160 }} />}
        {(kind === 'customers' || kind === 'opportunities' || kind === 'tasks') && actor.role === 'manager' &&
          <Select aria-label="筛选负责人" placeholder="全部负责人" allowClear options={owners.data ?? []}
            value={filters[kind === 'tasks' ? 'assignee_id' : 'owner_id']}
            onChange={(value) => filter(kind === 'tasks' ? 'assignee_id' : 'owner_id', value)} style={{ minWidth: 160 }} />}
      </div>
      {records.error && <Failure error={records.error} retry={() => void records.refetch()} />}
      {pipeline ? <SalesPipeline filters={filters} confirm={(row, target) => open({ type: 'transition', row, target })} />
        : cards && rows.length ? <div className="sales-customer-grid">{rows.map((row) => <Card key={row.id}
          title={<Link to={'/sales/customers/' + row.id}>{row.name}</Link>}>
          <Space direction="vertical"><span>{row.industry || '行业未填写'}</span>{actions(row)}</Space>
        </Card>)}</div>
        : kind === 'activities' && rows.length > 0
        ? <Timeline items={rows.map((row) => ({
          key: row.id, children: <>
            <Space wrap><Tag color="blue">{activityTypes[row.type as keyof typeof activityTypes]}</Tag>
              {row.type === 'visit' && <Tag>{statuses[String(row.status)]}</Tag>}
              <time dateTime={String(row.occurred_at)}>{localTime(row.occurred_at)}</time></Space>
            <p className="record-body">{row.content}</p>
            {row.visit_result && <p className="record-body"><strong>拜访结果</strong><br />{row.visit_result}</p>}
            {row.visit_result && !readOnly && <Link to={'/sales-followup?' + new URLSearchParams({
              customer_id: String(row.customer_id), activity_id: row.id,
            })}>用此纪要整理跟进</Link>}
            {actions(row)}
          </>,
        }))} />
        : <Table
            rowKey="id" columns={kind === 'activities' ? [{ title: '沟通记录', key: 'content' }] : columns}
            dataSource={rows} loading={records.isPending} pagination={false} scroll={{ x: 'max-content' }}
            locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无匹配记录" /> }}
          />}
      {!pipeline && <div className="pager">
        <Button disabled={!cursor || records.isFetching} onClick={() => setCursors((previous) => previous.slice(0, -1))}>上一页</Button>
        <span aria-live="polite">第 {cursors.length + 1} 页</span>
        <Button disabled={!records.data?.next_cursor || records.isFetching} onClick={() => {
          const next = records.data?.next_cursor;
          if (next) setCursors((previous) => [...previous, next]);
        }}>下一页</Button>
      </div>}
    </section>
    {(dialog?.type === 'edit' || create) && <EntityEditor kind={kind} actor={actor} customerId={customerId} row={dialog?.row}
      visitPlan={prefill}
      onClose={() => { setDialog(undefined); if (create) clearCreate(); }} onSaved={() => saved(title.record + '已保存')} />}
    {dialog?.type === 'transition' && <TransitionEditor kind={kind} actor={actor} row={dialog.row}
      initialTarget={dialog.target}
      onClose={() => setDialog(undefined)} onSaved={() => saved(title.record + '已更新')} />}
    {(dialog?.type === 'archive' || dialog?.type === 'activation') && <Modal
      open title={dialog.type === 'archive' ? '归档' + title.record : dialog.row.is_active ? '停用用户' : '启用用户'}
      okText="确认" cancelText="取消" confirmLoading={busy} onOk={() => void confirm()} onCancel={() => setDialog(undefined)}
    >
      {operationError !== undefined && <Failure error={operationError} />}
      <p>{dialog.type === 'archive'
        ? kind === 'customers' ? '归档后，客户资料和关联记录将变为只读，并从客户列表隐藏。' : '归档后，记录将从当前列表隐藏。'
        : dialog.row.is_active ? '停用后，该用户的现有会话将失效。' : '重新允许此用户登录。'}</p>
    </Modal>}
  </>;
}
