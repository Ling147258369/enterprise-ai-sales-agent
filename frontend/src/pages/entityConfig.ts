import { stages, statuses } from '../api/client';

export type Kind = 'customers' | 'contacts' | 'opportunities' | 'activities' | 'tasks' | 'users';
export type Option = { value: string; label: string };
export type Field = {
  key: string;
  label: string;
  type?: 'textarea' | 'email' | 'password' | 'date' | 'datetime' | 'select' | 'amount';
  max?: number;
  required?: boolean;
  createOnly?: boolean;
  choices?: Record<string, string>;
};
export const roles = { sales: '销售人员', manager: '销售主管', admin: '管理员' };
export const activityTypes = { meeting: '会议', call: '电话', email: '邮件', note: '备注', visit: '拜访计划' };
export const labels = {
  customers: { title: '客户管理', record: '客户', description: '查询客户资料和关联的销售记录。' },
  contacts: { title: '联系人', record: '联系人', description: '维护客户的主要联系人和联系信息。' },
  opportunities: { title: '销售商机', record: '商机', description: '查看商机金额、预计成交日期和销售阶段。' },
  activities: { title: '沟通记录', record: '沟通记录', description: '记录会议、电话、邮件和其他沟通。' },
  tasks: { title: '跟进任务', record: '任务', description: '查看负责人、截止时间和任务进展。' },
  users: { title: '用户管理', record: '用户', description: '设置角色、直属主管与账号启用状态。' },
};

const customer: Field = { key: 'customer_id', label: '所属客户', type: 'select', required: true, createOnly: true };
const opportunity: Field = { key: 'opportunity_id', label: '关联商机', type: 'select', createOnly: true };
const due: Field = { key: 'due_at', label: '截止时间（北京时间）', type: 'datetime', required: true };
export const fields: Record<Kind, Field[]> = {
  customers: [
    { key: 'name', label: '客户名称', required: true, max: 200 },
    { key: 'industry', label: '行业', max: 80 },
    { key: 'owner_id', label: '客户负责人', type: 'select' },
    { key: 'summary', label: '客户简介', type: 'textarea', max: 10000 },
  ],
  contacts: [
    { key: 'name', label: '联系人姓名', required: true, max: 100 },
    { key: 'title', label: '职务', max: 100 },
    { key: 'email', label: '邮箱', type: 'email', max: 254 },
    { key: 'phone', label: '电话', max: 40 },
  ],
  opportunities: [
    customer,
    { key: 'title', label: '商机名称', required: true, max: 200 },
    { key: 'amount', label: '金额（CNY）', type: 'amount', required: true },
    { key: 'owner_id', label: '商机负责人', type: 'select' },
    { key: 'expected_close_date', label: '预计成交日期', type: 'date' },
    { key: 'notes', label: '商机备注', type: 'textarea', max: 10000 },
  ],
  activities: [
    customer,
    opportunity,
    { key: 'type', label: '沟通类型', type: 'select', choices: activityTypes, required: true },
    { key: 'occurred_at', label: '沟通时间（北京时间）', type: 'datetime', required: true },
    { key: 'content', label: '沟通内容', type: 'textarea', required: true, max: 30000 },
  ],
  tasks: [
    customer,
    { key: 'title', label: '任务名称', required: true, max: 200 },
    { key: 'assignee_id', label: '任务负责人', type: 'select', required: true },
    due,
    opportunity,
    { key: 'source_activity_id', label: '来源沟通记录', type: 'select', createOnly: true },
    { key: 'description', label: '任务说明', type: 'textarea', max: 10000 },
    { key: 'priority', label: '优先级', type: 'select', required: true, choices: { high: '高', medium: '中', low: '低' } },
  ],
  users: [
    { key: 'email', label: '登录邮箱', required: true, type: 'email', createOnly: true, max: 254 },
    { key: 'display_name', label: '显示名称', required: true, max: 80 },
    { key: 'role', label: '用户角色', required: true, type: 'select', choices: roles },
    { key: 'manager_id', label: '直属主管', type: 'select' },
    { key: 'password', label: '登录密码', type: 'password', max: 256 },
  ],
};

export function options(choices: Record<string, string>): Option[] {
  return Object.entries(choices).map(([value, label]) => ({ value, label }));
}

export function availableTransitions(kind: Kind, current: string, isManager: boolean) {
  if (kind === 'tasks' || kind === 'activities') {
    return ({ open: ['in_progress', 'cancelled'], in_progress: ['done', 'cancelled'] } as Record<string, string[]>)[current] ?? [];
  }
  const active = ['needs_confirmed', 'solution', 'negotiation'];
  const index = active.indexOf(current);
  if (index === -1) return isManager ? active : [];
  return index === 2 ? [...active.slice(0, index), 'won', 'lost'] : active.filter((_, i) => i < index || i === index + 1);
}

export function needsStageReason(current: string, target: string) {
  if (!target) return false;
  return current === 'won' || current === 'lost' || Object.keys(stages).indexOf(target) < Object.keys(stages).indexOf(current);
}

export const stageOptions = options(stages);
export const statusOptions = options(statuses);
