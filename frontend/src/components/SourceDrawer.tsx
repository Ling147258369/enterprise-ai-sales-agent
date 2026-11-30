import { useQuery } from '@tanstack/react-query';
import { Button, Descriptions, Drawer, Space, Spin, Typography } from 'antd';
import { Link } from 'react-router-dom';
import { Citation, documentSource, locator } from '../api/ai';
import { api, ApiError, localTime, Row, stages, statuses } from '../api/client';
import { Failure } from './Feedback';

const fields: Record<string, string> = {
  name: '名称', industry: '行业', summary: '简介', title: '标题或职务', stage: '商机阶段',
  amount: '金额', currency: '货币', type: '类型', occurred_at: '发生时间', content: '沟通内容',
  status: '状态', due_at: '到期时间', completed_at: '完成时间',
};

export function SourceDrawer({ source, close }: { source: Citation | null; close: () => void }) {
  const details = useQuery({
    queryKey: ['ai', 'source', source],
    enabled: Boolean(source),
    retry: false,
    queryFn: async () => {
      if (!source) return null;
      if (source.kind === 'knowledge') return { chunk: await documentSource(source) };
      const crm = await api<Row>('/' + source.entity + '/' + source.id);
      if (crm.version !== source.version || crm.archived_at) {
        throw new ApiError(410, 'SOURCE_EXPIRED', '来源记录已更新，请重新执行分析。');
      }
      return { crm };
    },
  });
  const crm = details.data?.crm;

  return <Drawer title={source?.title ?? '查看来源'} aria-label={source?.title ?? '查看来源'}
    open={Boolean(source)} onClose={close} width="min(736px, 100vw)">
    {details.isFetching && <Spin />}
    {!details.isFetching && details.error && <Failure error={details.error} retry={() => void details.refetch()} />}
    {!details.isFetching && details.data?.chunk && <Space direction="vertical">
      <Typography.Text type="secondary">{locator(details.data.chunk)} · 版本 {details.data.chunk.content_version}</Typography.Text>
      <div className="ai-prewrap">{details.data.chunk.excerpt}</div>
      <Typography.Text copyable>文档 ID {details.data.chunk.document_id}</Typography.Text>
    </Space>}
    {!details.isFetching && crm && source?.kind === 'crm' && <>
      <Descriptions column={1} items={Object.entries(fields).flatMap(([key, label]) => {
        const value = crm[key];
        if (value == null || value === '') return [];
        const text = key.endsWith('_at') ? localTime(value)
          : (key === 'stage' ? stages[String(value)] : key === 'status' ? statuses[String(value)] : undefined) ?? String(value);
        return [{ key, label, children: <span className="ai-prewrap">{text}</span> }];
      })} />
      <Typography.Text copyable>来源 ID {source.id}</Typography.Text>
      <div><Link to={'/customers/' + source.customer_id}>打开客户详情</Link></div>
    </>}
  </Drawer>;
}

export function CitationButton({ source, open }: { source: Citation; open: (item: Citation) => void }) {
  return <Button size="small" onClick={() => open(source)}>
    {source.kind === 'knowledge' ? source.name + ' · ' + locator(source) : source.title}
  </Button>;
}
