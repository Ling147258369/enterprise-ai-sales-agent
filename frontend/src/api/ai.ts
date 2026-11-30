import { api } from './client';
import type { SalesIntent, SalesResult } from './sales';

export type Intent = 'customer_analysis' | 'knowledge_qa' | 'combined_query' | SalesIntent;
export type RunStatus = 'pending' | 'running' | 'awaiting_customer' | 'awaiting_approval' | 'completed' | 'failed' | 'cancelled';
export type CrmSource = {
  kind: 'crm'; id: string; entity: 'customers' | 'contacts' | 'opportunities' | 'activities' | 'tasks';
  title: string; customer_id: string; version: number; text?: string;
};
export type KnowledgeSource = {
  kind: 'knowledge'; document_id: string; chunk_id: string; content_version: number;
  name: string; title: string; page: number | null; section: string | null; chunk_index: number; score?: number;
};
export type SearchHit = Omit<KnowledgeSource, 'kind' | 'title'> & { excerpt: string };
export type Citation = CrmSource | KnowledgeSource;
export type Section = {
  category: string; kind: 'fact' | 'inference' | 'recommendation' | 'gap';
  text: string; citations: Citation[]; priority?: '高' | '中' | '低';
};
export type AgentProgress = {
  agent_name: 'customer_insight' | 'product_knowledge' | 'sales_workflow';
  status: 'running' | 'completed' | 'failed';
  duration_ms?: number; tool_name?: string | null; evidence_count?: number; error_code?: string;
};
export type Run = {
  agents?: AgentProgress[];
  id: string; conversation_id: string; customer_id: string | null; intent: Intent | null;
  status: RunStatus; step: string | null; created_at: string; model_name: string | null;
  error_code: string | null; error_message: string | null; duration_ms: number | null;
  result_unavailable?: string; result_expires_at: string;
  result?: {
    query: string; answer?: string; sections: Section[]; crm_summary?: CrmSource[];
    limited?: string[]; candidates?: { id: string; name: string; industry: string | null; owner: string | null }[];
    workflow?: SalesResult;
  } | null;
};
export type Page<T> = { items: T[]; next_cursor: string | null };
export type ModelConfig = { chat_configured: boolean; embedding_configured: boolean; knowledge_configured: boolean };
export type Check = {
  chat: { ok: boolean; message?: string };
  embedding: { ok: boolean; message?: string };
  embedding_dimension: number; duration_ms: number;
};
export type Visibility = 'company' | 'managers' | 'admin';
export type Document = {
  id: string; name: string; file_type: string; size_bytes: number; sha256: string;
  status: 'uploaded' | 'processing' | 'ready' | 'failed' | 'archived' | 'deleting';
  visibility: Visibility; version: number; content_version: number; chunk_count: number;
  embedding_model: string | null; embedding_dimension: number | null;
  uploaded_by: string; created_at: string; updated_at?: string; lease_until?: string;
  error_code: string | null; error_message: string | null; processing_expired?: boolean;
  favorite?: boolean;
};

export const intentLabels: Record<Intent, string> = {
  customer_analysis: '客户分析', knowledge_qa: '产品知识', combined_query: '客户与产品匹配',
  visit_preparation: '拜访准备', meeting_summary: '会议纪要', sales_followup: '销售跟进',
  email_draft: '邮件草稿', action_proposal: '行动建议',
};
export const runLabels: Record<RunStatus, string> = {
  pending: '等待执行', running: '正在执行', awaiting_customer: '等待选择客户',
  awaiting_approval: '等待人工审批', completed: '生成完成', failed: '执行失败', cancelled: '已取消',
};
export const stepLabels: Record<string, string> = {
  classify_intent: '正在识别用户意图', resolve_customer: '正在匹配客户',
  load_customer_context: '正在读取客户资料', retrieve_knowledge: '正在检索产品知识',
  prepare_context: '正在整理来源', generate_answer: '正在生成分析', validate_answer: '正在校验来源',
  generate_visit_plan: '正在生成拜访方案', extract_meeting: '正在提取会议内容',
  generate_followup: '正在生成跟进建议', generate_email_draft: '正在生成邮件草稿',
  generate_action_proposals: '正在生成行动建议', validate_sales_output: '正在校验结构与引用',
};

export function isActive(run?: Run | null) {
  return run?.status === 'pending' || run?.status === 'running';
}

export function locator(source: Pick<KnowledgeSource, 'page' | 'section' | 'chunk_index'>) {
  if (source.page) return '第 ' + source.page + ' 页';
  return source.section || '第 ' + (source.chunk_index + 1) + ' 个片段';
}

export function documentSource(source: KnowledgeSource) {
  return api<SearchHit>('/documents/' + source.document_id + '/chunks/' + source.chunk_id
    + '?content_version=' + source.content_version);
}
