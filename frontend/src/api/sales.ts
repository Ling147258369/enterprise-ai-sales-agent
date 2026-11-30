import type { CrmSource, KnowledgeSource, Page, Run } from './ai';
import { api, Page as CrmPage, Row } from './client';

export type SalesIntent = 'visit_preparation' | 'meeting_summary' | 'sales_followup' | 'email_draft' | 'action_proposal';
export type VisitPlan = {
  primary_objective: string; secondary_objectives: string[]; confirmation_points: string[];
  expected_outcome: string; agenda: { topic: string; discussion: string }[];
  products: { source_id: string; quote: string; need: string; rationale: string; conditions: string }[];
  questions: string[]; risks: string[]; next_steps: string[]; unknowns: string[];
  history_facts?: { source_id: string; quote: string }[];
};
export type EmailDraft = {
  subject: string; body: string; recipients: { id: string; name: string; email?: string }[];
  attachments: string[]; confirmations: string[];
};
export type SalesResult = {
  version: number; user_edited?: boolean;
  profile: { id: string; name: string; industry?: string; owner?: string; summary?: string; latest_activity_at?: string };
  visit_request?: { visit_date?: string; objective?: string; format?: string; attendees?: string[]; duration_minutes?: number };
  opportunity_id?: string; activity_id?: string; meeting_content?: string;
  crm_summary: (CrmSource & { stale?: boolean; source_id?: string })[]; knowledge_sources: Record<string, KnowledgeSource>;
  knowledge_insufficient: boolean; visit_plan?: VisitPlan;
  meeting?: Record<string, string | string[] | null>;
  followup: Record<string, string | string[]>;
  email_draft?: EmailDraft; approval_ids: string[]; approval_statuses: Record<string, ApprovalStatus>;
};

export const actionLabels = {
  create_followup_task: '创建跟进任务', update_opportunity_stage: '更新商机阶段',
  update_opportunity_notes: '更新商机备注', create_activity: '创建沟通记录',
};
export const approvalLabels = {
  pending: '待审批', approved: '已批准', rejected: '已拒绝', executing: '正在执行',
  executed: '执行成功', failed: '执行失败', cancelled: '已取消', expired: '已过期',
};
export type ActionType = keyof typeof actionLabels;
export type ApprovalStatus = keyof typeof approvalLabels;
export type Parameters = Record<string, string | null>;
export type Approval = {
  id: string; run_id: string; customer_id: string; customer_name: string; opportunity_title?: string;
  action_type: ActionType; status: ApprovalStatus; version: number; expected_resource_version: number;
  payload_hash: string; before_values: Parameters; proposed_payload: Parameters; pending_payload: Parameters;
  reviewed_version?: number; approved_payload?: Parameters; proposal_reason: string; rejection_reason?: string;
  evidence_refs: ({ kind: 'meeting_input'; quote: string; run_id: string } | (CrmSource & { quote: string }))[];
  audit?: { id: string; action: string; created_at: string; outcome: string }[];
  execution_result?: { entity?: string; id?: string; message?: string }; expires_at: string; created_at: string;
};
export type CustomerOption = { value: string; label: string };

export const priorityLabels: Record<string, string> = { high: '高', medium: '中', low: '低' };

export const salesApi = {
  start: (input: unknown) => api<Run>('/agent/runs', 'POST', input),
  run: (id: string) => api<Run>('/agent/runs/' + id),
  history: (customer: string, after: string, intents: SalesIntent[]) => {
    const filters = new URLSearchParams({ ...(customer ? { customer_id: customer } : {}), ...(after ? { after } : {}) });
    intents.forEach((intent) => filters.append('intent', intent));
    return api<Page<Run>>('/agent/runs?' + filters);
  },
  select: (id: string, customer_id: string) => api<Run>('/agent/runs/' + id + '/input', 'POST', { customer_id }),
  save: (id: string, data: unknown) => api<Run>('/agent/runs/' + id + '/draft', 'PATCH', data),
  regenerate: (id: string, email = false) =>
    api<Run>('/agent/runs/' + id + '/regenerate' + (email ? '?draft=email' : ''), 'POST'),
  timeline: (id: string) => api<{ items: { id: number; at?: string; event: string; data: Record<string, string> }[] }>(
    '/agent/runs/' + id + '/timeline'),
  approvals: (filters: Record<string, string>) => api<Page<Approval>>('/approvals?' + new URLSearchParams(filters)),
  approval: (id: string) => api<Approval>('/approvals/' + id),
  editApproval: (id: string, version: number, parameters: Parameters) =>
    api<Approval>('/approvals/' + id, 'PATCH', { version, parameters }),
  decide: (id: string, decision: 'approve' | 'reject' | 'cancel', data: unknown) =>
    api<Approval>('/approvals/' + id + '/' + decision, 'POST', data),
  assignable: (id: string) => api<{ items: Row[] }>('/customers/' + id + '/assignable-users'),
  customers: (name: string, cursor: string | null) => api<CrmPage>('/customers?' + new URLSearchParams({
    limit: '100', ...(name ? { q: name } : {}), ...(cursor ? { cursor } : {}),
  })),
  customer: (id: string) => api<Row>('/customers/' + id),
  related: (kind: 'opportunities' | 'activities', id: string, cursor: string | null) =>
    api<CrmPage>('/' + kind + '?' + new URLSearchParams({ customer_id: id, limit: '100', ...(cursor ? { cursor } : {}) })),
};
