import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Form, Input, Modal, Select } from 'antd';
import type { Rule } from 'antd/es/form';
import { api, ApiError, localTime, Page, Row, stages, statuses, User } from '../api/client';
import { Failure } from '../components/Feedback';
import {
  activityTypes, availableTransitions, Field, fields, Kind, labels, needsStageReason, Option,
} from './entityConfig';

type Props = {
  kind: Kind;
  actor: User;
  customerId?: string;
  row?: Row;
  onClose: () => void;
  onSaved: () => Promise<void>;
};
type FormValues = Record<string, string | undefined>;

async function allRows(path: string, filters: Record<string, string> = {}): Promise<Row[]> {
  const query = new URLSearchParams({ limit: '100', ...filters });
  const rows: Row[] = [];
  let cursor: string | null = null;
  do {
    if (cursor) query.set('cursor', cursor);
    const page: Page = await api<Page>(path + '?' + query.toString());
    rows.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return rows;
}

function localDateTime(value: string) {
  return new Date(Date.parse(value) + 8 * 60 * 60 * 1000).toISOString().slice(0, 16);
}

function editorFields(kind: Kind, actor: User, customerId: string | undefined, row: Row | undefined) {
  return fields[kind].filter((field) =>
    !(row && field.createOnly)
    && !(customerId && field.key === 'customer_id')
    && !(kind === 'customers' && actor.role !== 'manager' && field.key === 'owner_id'),
  );
}

function startingValues(kind: Kind, actor: User, list: Field[], row?: Row): FormValues {
  if (!row) return {
    ...(kind === 'users' ? { role: 'sales' } : {}),
    ...(kind === 'customers' ? { owner_id: actor.id } : {}),
    ...(kind === 'opportunities' ? { amount: '0.00' } : {}),
    ...(kind === 'tasks' ? { priority: 'medium' } : {}),
    ...(kind === 'activities' ? { type: 'meeting', occurred_at: localDateTime(new Date().toISOString()) } : {}),
  };
  return Object.fromEntries(list.filter((item) => item.key !== 'password').map((item) => {
    const value = row[item.key];
    return [item.key, value == null ? undefined : item.type === 'datetime' ? localDateTime(String(value)) : String(value)];
  }));
}

export function EntityEditor({ kind, actor, customerId, row, onClose, onSaved, visitPlan, visit }: Props & {
  visitPlan?: string; visit?: boolean;
}) {
  const [form] = Form.useForm<FormValues>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [duplicate, setDuplicate] = useState<string>();
  const [currentRow, setCurrentRow] = useState(row);
  const chosenCustomer = Form.useWatch('customer_id', form);
  const selectedRole = Form.useWatch('role', form);
  const scope = customerId ?? currentRow?.customer_id?.toString() ?? chosenCustomer;
  const list = editorFields(kind, actor, customerId, currentRow);
  const baseline = startingValues(kind, actor, list, currentRow);
  const initial: FormValues = {
    ...baseline,
    ...((visit || visitPlan) && !currentRow ? { type: 'visit', content: visitPlan } : {}),
    ...(visitPlan && currentRow ? { content: visitPlan } : {}),
  };
  const customers = useQuery({
    queryKey: ['crm', 'editor-customers'],
    enabled: !currentRow && !customerId && ['opportunities', 'tasks', 'activities'].includes(kind),
    queryFn: () => allRows('/customers'),
  });
  const owners = useQuery({
    queryKey: ['crm', 'form-owners', kind === 'customers' ? 'customer' : scope],
    enabled: kind === 'customers' ? actor.role === 'manager' : !!scope && (kind === 'opportunities' || kind === 'tasks'),
    queryFn: async () => {
      const response = await api<{ items: { id: string; display_name: string }[] }>(
        kind === 'customers' ? '/customers/owner-options' : '/customers/' + scope + '/assignable-users',
      );
      return response.items.map(({ id, display_name }) => ({ value: id, label: display_name }));
    },
  });
  const managers = useQuery({
    queryKey: ['crm', 'editor-managers'],
    enabled: kind === 'users',
    queryFn: async () => (await allRows('/users')).filter((user) => user.role === 'manager' && user.is_active),
  });
  const opportunities = useQuery({
    queryKey: ['crm', 'editor-opportunities', scope],
    enabled: !!scope && !currentRow && (kind === 'activities' || kind === 'tasks'),
    queryFn: () => allRows('/opportunities', { customer_id: scope! }),
  });
  const activities = useQuery({
    queryKey: ['crm', 'editor-activities', scope],
    enabled: !!scope && !currentRow && kind === 'tasks',
    queryFn: () => allRows('/activities', { customer_id: scope! }),
  });

  const optionLookup: Record<string, Option[] | undefined> = {
    customer_id: customers.data?.map((item) => ({ value: item.id, label: String(item.name) + ' · ' + item.id.slice(0, 8) })),
    owner_id: owners.data,
    assignee_id: owners.data,
    manager_id: managers.data?.map((item) => ({ value: item.id, label: String(item.display_name) })),
    opportunity_id: opportunities.data?.map((item) => ({ value: item.id, label: String(item.title) })),
    source_activity_id: activities.data?.map((item) => ({
      value: item.id,
      label: activityTypes[item.type as keyof typeof activityTypes] + ' · ' + localTime(item.occurred_at) + ' · ' + String(item.content).slice(0, 55),
    })),
  };

  async function submit(values: FormValues) {
    setBusy(true);
    setError(undefined);
    const payload: Record<string, string | number | null> = {};
    for (const field of list) {
      if (field.key === 'manager_id' && values.role !== 'sales') {
        if (currentRow?.manager_id) payload.manager_id = null;
        continue;
      }
      const entered = values[field.key];
      const value = field.type === 'password' ? entered : entered?.trim();
      if (currentRow && (value || undefined) === (baseline[field.key] || undefined)) continue;
      if (field.type === 'password' && !value) continue;
      if (value) payload[field.key] = field.type === 'datetime' ? value + ':00+08:00' : value;
      else if (currentRow && !field.required) payload[field.key] = null;
    }
    if (currentRow) payload.version = currentRow.version;
    else if (customerId && kind !== 'contacts') payload.customer_id = customerId;
    const path = currentRow
      ? '/' + kind + '/' + currentRow.id
      : kind === 'contacts' ? '/customers/' + customerId + '/contacts' : '/' + kind;
    try {
      if (kind === 'customers' && actor.role === 'sales' && !currentRow && typeof payload.name === 'string'
        && duplicate !== payload.name.trim().toLowerCase()) {
        const name = payload.name.trim().toLowerCase();
        const matches = await allRows('/customers', { q: payload.name });
        if (matches.some((item) => String(item.name).trim().toLowerCase() === name)) {
          setDuplicate(name);
          return;
        }
        setDuplicate(undefined);
      }
      await api(path, currentRow ? 'PATCH' : 'POST', payload);
      await onSaved();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }

  async function reload() {
    if (!currentRow) return;
    try {
      const latest = kind === 'users'
        ? (await allRows('/users')).find((item) => item.id === currentRow.id)
        : await api<Row>('/' + kind + '/' + currentRow.id);
      if (!latest) return;
      setCurrentRow(latest);
      form.resetFields();
      form.setFieldsValue(startingValues(kind, actor, list, latest));
      setError(undefined);
    } catch (cause) {
      setError(cause);
    }
  }

  function fieldControl(field: Field) {
    if (field.type === 'textarea') return <Input.TextArea rows={4} maxLength={field.max} />;
    if (field.type === 'password') return <Input.Password autoComplete="new-password" maxLength={field.max} />;
    if (field.type === 'select') {
      const available = field.choices
        ? Object.entries(field.choices).map(([value, label]) => ({ value, label }))
        : [...(optionLookup[field.key] ?? [])];
      const original = initial[field.key];
      if (original && !available.some((option) => option.value === original)) {
        available.push({ value: original, label: original });
      }
      return <Select
        showSearch optionFilterProp="label" allowClear={!field.required && !(currentRow && field.key === 'owner_id')}
        options={available} disabled={!field.choices && field.key !== 'customer_id' && (field.key !== 'manager_id' && kind !== 'customers' && !scope)}
        onChange={() => {
          if (field.key === 'customer_id') form.setFieldsValue({ owner_id: undefined, assignee_id: undefined, opportunity_id: undefined, source_activity_id: undefined });
        }}
      />;
    }
    const inputType = field.type === 'datetime' ? 'datetime-local' : field.type === 'date' || field.type === 'email' ? field.type : 'text';
    return <Input type={inputType} maxLength={field.max} inputMode={field.type === 'amount' ? 'decimal' : undefined} />;
  }

  const queryErrors = [customers, owners, managers, opportunities, activities];
  const choicesFailed = queryErrors.find((query) => query.error);
  return <Modal open title={visit && !currentRow ? '创建拜访' : (currentRow ? '编辑' : '新建') + labels[kind].record}
    okText={duplicate ? '仍然创建' : '保存'} cancelText="取消"
    onOk={() => form.submit()} onCancel={onClose} confirmLoading={busy}>
    {error !== undefined && <Failure error={error}
      retry={error instanceof ApiError && error.code === 'VERSION_CONFLICT' ? () => void reload() : undefined} />}
    {choicesFailed && <Failure error={choicesFailed.error} retry={() => void choicesFailed.refetch()} />}
    {duplicate && <Alert type="warning" showIcon message="已有同名客户。确认是另一家公司后可继续创建。" />}
    <Form form={form} layout="vertical" initialValues={initial} onFinish={(values) => void submit(values)}
      onValuesChange={(changes) => { if ('name' in changes) setDuplicate(undefined); }} preserve={false}>
      {list.filter((field) => field.key !== 'manager_id' || (selectedRole ?? initial.role) === 'sales').map((field) => {
        const rules: Rule[] = [];
        if (field.required || (field.type === 'password' && !currentRow)) {
          rules.push({ required: true, whitespace: field.type !== 'select', message: '请输入或选择' + field.label });
        }
        if (field.type === 'email') rules.push({ type: 'email', message: '请输入有效邮箱' });
        if (field.type === 'password') rules.push({ min: 12, message: '密码至少 12 个字符' });
        if (field.type === 'amount') rules.push({ pattern: /^\d{1,16}(\.\d{1,2})?$/, message: '请输入最多 16 位整数和 2 位小数的金额' });
        return <Form.Item key={field.key} name={field.key} label={field.label} rules={rules}
          extra={field.type === 'password' && currentRow ? '留空时保留当前密码' : undefined}>
          {fieldControl(field)}
        </Form.Item>;
      })}
    </Form>
  </Modal>;
}

export function TransitionEditor({ kind, actor, row, onClose, onSaved, initialTarget }: Required<Pick<Props,
  'kind' | 'actor' | 'row' | 'onClose' | 'onSaved'>> & { initialTarget?: string }) {
  const [form] = Form.useForm<FormValues>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const field = kind === 'opportunities' ? 'stage' : 'status';
  const transitionLabel = kind === 'tasks' ? '任务状态' : kind === 'activities' ? '拜访状态' : '商机阶段';
  const current = String(row[field]);
  const target = Form.useWatch(field, form) ?? initialTarget;
  const choices = field === 'status' ? statuses : stages;
  const requiresResult = kind === 'activities' && target === 'done';
  const requiresReason = field === 'stage' && needsStageReason(current, target ?? '');
  const options = availableTransitions(kind, current, actor.role === 'manager').map((value) => ({ value, label: choices[value] }));
  const submit = async (values: FormValues) => {
    setBusy(true);
    setError(undefined);
    try {
      await api('/' + kind + '/' + row.id + '/' + field, 'PATCH', {
        version: row.version, [field]: values[field],
        ...(requiresResult ? { content: values.content?.trim() } : {}),
        ...(kind === 'tasks' && values.status === 'done' && values.feedback?.trim() ? { reason: values.feedback.trim() } : {}),
        ...(field === 'stage' && values.reason?.trim() ? { reason: values.reason.trim() } : {}),
      });
      await onSaved();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  };
  return <Modal open title={field === 'status' ? '更新状态' : '变更阶段'} okText="保存" cancelText="取消"
    confirmLoading={busy} onOk={() => form.submit()} onCancel={onClose}>
    {error !== undefined && <Failure error={error} />}
    <p>当前{transitionLabel}：{choices[current]}</p>
    <Form form={form} layout="vertical" initialValues={initialTarget ? { [field]: initialTarget } : undefined}
      onFinish={(values) => void submit(values)} preserve={false}>
      <Form.Item name={field} label={transitionLabel} rules={[{ required: true, message: '请选择' + transitionLabel }]}>
        <Select options={options} />
      </Form.Item>
      {requiresResult && <Form.Item name="content" label="拜访结果与会议纪要"
        rules={[{ required: true, whitespace: true, message: '请输入拜访结果或会议纪要' }]}>
        <Input.TextArea rows={5} maxLength={30000} />
      </Form.Item>}
      {kind === 'tasks' && target === 'done' && <Form.Item name="feedback" label="完成反馈（选填）">
        <Input.TextArea rows={3} maxLength={1000} />
      </Form.Item>}
      {field === 'stage' && <Form.Item name="reason" label={requiresReason ? '变更原因' : '变更原因（选填）'}
        rules={[{ required: requiresReason, whitespace: true, message: '请填写变更原因' }]}>
        <Input.TextArea rows={3} maxLength={1000} />
      </Form.Item>}
    </Form>
  </Modal>;
}
