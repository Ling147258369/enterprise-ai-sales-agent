import { Space, Tag, Tooltip } from 'antd';
import type { AgentProgress } from '../api/ai';

const names: Record<AgentProgress['agent_name'], string> = {
  customer_insight: '客户洞察',
  product_knowledge: '产品知识',
  sales_workflow: '销售工作流',
};
const statuses = {
  running: { label: '执行中', color: 'processing' },
  completed: { label: '已完成', color: 'success' },
  failed: { label: '失败', color: 'error' },
};

export function AgentProgressList({ agents }: { agents?: AgentProgress[] }) {
  if (!agents?.length) return null;
  return <Space wrap role="status" aria-label="智能体执行状态">
    {agents.map((agent) => {
      const label = <>
        {names[agent.agent_name]} · {statuses[agent.status].label}
        {agent.evidence_count ? ' · ' + agent.evidence_count + ' 条来源' : ''}
      </>;
      const detail = [agent.tool_name, agent.duration_ms === undefined ? null
        : (agent.duration_ms / 1000).toFixed(1) + ' 秒'].filter(Boolean).join(' · ');
      return <Tooltip key={agent.agent_name} title={detail || undefined} trigger={['hover', 'focus']}>
        <Tag className="sales-agent-tag" color={statuses[agent.status].color}
          tabIndex={detail ? 0 : undefined}>{label}</Tag>
      </Tooltip>;
    })}
  </Space>;
}
