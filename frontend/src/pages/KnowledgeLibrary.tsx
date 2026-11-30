import { useLayoutEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, Descriptions, Drawer, Input, Popconfirm, Segmented, Select, Skeleton, Space, Table, Tag, Typography } from 'antd';
import { api, errorText, localTime } from '../api/client';
import { Check, Document, ModelConfig, Page, SearchHit, Visibility } from '../api/ai';
import { CitationButton, SourceDrawer } from '../components/SourceDrawer';
import { Failure } from '../components/Feedback';

const states: Record<Document['status'], { label: string; color?: string }> = {
  uploaded: { label: '已上传', color: 'blue' },
  processing: { label: '处理中', color: 'processing' },
  ready: { label: '可检索', color: 'green' },
  failed: { label: '处理失败', color: 'red' },
  archived: { label: '已归档' },
  deleting: { label: '待完成清理', color: 'orange' },
};
const accessLabels: Record<Visibility, string> = { company: '企业全员', managers: '主管与管理员', admin: '仅管理员' };

export function KnowledgeLibrary({ admin, personal = false }: { admin: boolean; personal?: boolean }) {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [after, setAfter] = useState<string>();
  const [file, setFile] = useState<File>();
  const [visibility, setVisibility] = useState<Visibility>('company');
  const [fileVersion, setFileVersion] = useState(0);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [documentSelection, setDocumentSelection] = useState<string>();
  const selected = personal ? params.get('document_id') ?? undefined : documentSelection;
  const detailSurface = useRef<HTMLDivElement>(null);
  const detailOrigin = useRef<HTMLElement | null>(null);
  const detailMotion = useRef<Animation | null>(null);
  const closingDetail = useRef(false);
  const wasOpen = useRef(false);
  const setSelected = (id?: string) => {
    if (!personal) { setDocumentSelection(id); return; }
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (id) next.set('document_id', id);
      else next.delete('document_id');
      return next;
    });
    if (id) {
      void api('/sales/preferences/document/' + id, 'PUT', { action: 'view' })
        .then(() => client.invalidateQueries({ queryKey: ['ai', 'documents'] }))
        .catch((cause) => setError(errorText(cause)));
    }
  };
  const open = Boolean(selected);
  function detailTransform(surface: HTMLElement) {
    const origin = detailOrigin.current?.getBoundingClientRect();
    const panel = surface.getBoundingClientRect();
    if (!origin?.width || !panel.width || !panel.height) return;
    return `translate(${origin.left - panel.left}px, ${origin.top - panel.top}px) scale(${origin.width / panel.width}, ${origin.height / panel.height})`;
  }
  useLayoutEffect(() => {
    closingDetail.current = false;
    const opening = open && !wasOpen.current;
    wasOpen.current = open;
    const frame = personal && opening && !matchMedia('(prefers-reduced-motion: reduce)').matches
      ? requestAnimationFrame(() => {
        const surface = detailSurface.current;
        const transform = surface && detailTransform(surface);
        if (transform) {
          detailMotion.current = surface.animate?.(
            [{ transform, opacity: .4 }, { transform: 'none', opacity: 1 }],
            { duration: 260, easing: 'cubic-bezier(.2,.75,.25,1)' },
          );
        }
      }) : undefined;
    return () => {
      if (frame !== undefined) cancelAnimationFrame(frame);
      detailMotion.current?.cancel();
    };
  }, [open, personal, selected]);
  function closeDetail() {
    if (closingDetail.current) return;
    const surface = detailSurface.current;
    if (!personal || !surface?.animate || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setSelected(undefined);
      return;
    }
    const current = getComputedStyle(surface).transform;
    detailMotion.current?.cancel();
    const transform = detailTransform(surface);
    if (!transform) {
      setSelected(undefined);
      return;
    }
    const motion = surface.animate([{ transform: current }, { transform, opacity: 0 }],
      { duration: 180, easing: 'ease-in', fill: 'forwards' });
    closingDetail.current = true;
    detailMotion.current = motion;
    void motion.finished.then(() => setSelected(undefined), () => {});
  }
  const [name, setName] = useState('');
  const [view, setView] = useState('all');
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<SearchHit[]>();
  const [source, setSource] = useState<SearchHit>();
  const [searching, setSearching] = useState(false);
  const [check, setCheck] = useState<Check>();
  const [checking, setChecking] = useState(false);
  const config = useQuery({ queryKey: ['ai', 'config'], queryFn: () => api<ModelConfig>('/ai/config') });
  const documents = useQuery({
    queryKey: ['ai', 'documents', after, name, view],
    queryFn: () => {
      const filter = new URLSearchParams({ ...(after ? { after } : {}), ...(name ? { q: name } : {}),
        ...(view === 'all' ? {} : { view }) }).toString();
      return api<Page<Document>>('/documents' + (filter ? '?' + filter : ''));
    },
    refetchInterval: ({ state }) => state.data?.items.some((item) =>
      item.status === 'uploaded' || (item.status === 'processing' && !item.processing_expired)) ? 2000 : false,
  });
  const detail = useQuery({
    queryKey: ['ai', 'document', selected],
    queryFn: () => api<Document>('/documents/' + selected),
    enabled: Boolean(selected),
    retry: false,
    refetchInterval: ({ state }) => state.data?.status === 'uploaded'
      || (state.data?.status === 'processing' && !state.data.processing_expired) ? 2000 : false,
  });

  async function mutate(operation: () => Promise<unknown>) {
    setPending(true);
    setError('');
    try {
      await operation();
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setPending(false);
      void client.invalidateQueries({ queryKey: ['ai', 'documents'] });
      void client.invalidateQueries({ queryKey: ['ai', 'document'] });
    }
  }

  async function upload() {
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    form.append('visibility', visibility);
    await mutate(async () => {
      const document = await api<Document>('/documents', 'POST', form);
      setSelected(document.id);
      setFile(undefined);
      setFileVersion((current) => current + 1);
      setAfter(undefined);
    });
  }

  async function runSearch() {
    setError('');
    setHits(undefined);
    setSearching(true);
    try {
      const response = await api<{ items: SearchHit[] }>('/knowledge/search', 'POST', { query });
      setHits(response.items);
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setSearching(false);
    }
  }

  async function checkConfiguration() {
    setError('');
    setCheck(undefined);
    setChecking(true);
    try {
      setCheck(await api<Check>('/ai/config/check', 'POST'));
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setChecking(false);
    }
  }

  const row = detail.data;
  const notConfigured = config.data && (!config.data.knowledge_configured || !config.data.embedding_configured);
  return <div className={personal ? 'sales-view' : undefined}>
    <div className={personal ? 'sales-page-heading' : 'page-heading'}>
      {personal ? <h1>产品知识库</h1> : <Typography.Title level={2}>企业产品知识库</Typography.Title>}
      {personal ? <Link className="ant-btn ant-btn-primary" to={'/sales/ai-assistant?' + new URLSearchParams({
        mode: 'knowledge', ...(query.trim() ? { question: query.trim() } : {}),
      })}>AI 知识问答</Link> : <Button onClick={() => void documents.refetch()} loading={documents.isFetching}>刷新文档</Button>}
    </div>
    <div className="ai-stack">
      {notConfigured && <Alert showIcon type="warning" message="文档索引需要配置向量模型和知识库存储。" />}
      {config.error && <Failure error={config.error} retry={() => void config.refetch()} />}
      {error && <Alert showIcon type="error" message={error} />}
      {admin && <div className="knowledge-tools">
        <Card title="上传文档" size="small">
          <Space direction="vertical">
            <input key={fileVersion} type="file" aria-label="选择知识文档" accept=".pdf,.md,.txt"
              onChange={(event) => setFile(event.target.files?.[0])} />
            <Typography.Text type="secondary">PDF、Markdown、UTF-8 TXT，最大 10 MiB。</Typography.Text>
            <Space wrap>
              <Select aria-label="文档可见范围" value={visibility} onChange={setVisibility}
                options={Object.entries(accessLabels).map(([value, label]) => ({ value, label }))} />
              <Button type="primary" disabled={!file} loading={pending} onClick={() => void upload()}>上传并处理</Button>
            </Space>
          </Space>
        </Card>
        <Card title="模型连接" size="small" extra={<Button loading={checking} onClick={() => void checkConfiguration()}>测试连接</Button>}>
          <Space wrap>
            <Tag color={config.data?.chat_configured ? 'blue' : undefined}>{config.data?.chat_configured ? '已配置聊天模型' : '聊天模型待配置'}</Tag>
            <Tag color={config.data?.embedding_configured ? 'blue' : undefined}>{config.data?.embedding_configured ? '已配置向量模型' : '向量模型待配置'}</Tag>
          </Space>
          {check && <ul className="model-check">
            <li>聊天模型 {check.chat.ok ? '通过' : check.chat.message || '未通过'}</li>
            <li>向量模型 {check.embedding.ok ? '通过 · ' + check.embedding_dimension + ' 维' : check.embedding.message || '未通过'}</li>
          </ul>}
        </Card>
      </div>}
      <Card title={personal ? '检索产品资料' : '检索测试'} size="small">
        <Space.Compact block>
          <Input aria-label="知识检索问题" maxLength={1000} value={query} onChange={(event) => setQuery(event.target.value)}
            onPressEnter={() => { if (query.trim() && !searching && !notConfigured) void runSearch(); }}
            placeholder="输入希望在资料中核对的问题" />
          <Button type="primary" loading={searching} disabled={!query.trim() || Boolean(notConfigured)}
            onClick={() => void runSearch()}>检索</Button>
        </Space.Compact>
        {!!hits?.length && hits.map((hit) => <div key={hit.chunk_id} className="ai-source-summary">
          <Space wrap>
            <CitationButton source={{ ...hit, kind: 'knowledge', title: hit.name }} open={() => setSource(hit)} />
            {!personal && <Tag>相似度 {(hit.score ?? 0).toFixed(3)}</Tag>}
          </Space>
          <p className="ai-prewrap">{hit.excerpt}</p>
        </div>)}
        {hits?.length === 0 && <div className="ai-source-summary"><Typography.Text type="secondary">没有找到符合阈值的可访问片段。</Typography.Text></div>}
      </Card>
      {documents.error && <Failure error={documents.error} retry={() => void documents.refetch()} />}
      <Card title="知识文档" size="small">
        {personal && <Space wrap className="sales-document-search">
          <Segmented options={[{ label: '全部文档', value: 'all' }, { label: '收藏', value: 'favorite' }, { label: '最近浏览', value: 'recent' }]}
            value={view} onChange={(value) => { setView(value); setAfter(undefined); }} />
          <Input.Search aria-label="搜索文档名称" placeholder="搜索文档名称" allowClear maxLength={200}
            onSearch={(value) => { setName(value.trim()); setAfter(undefined); }} />
        </Space>}
        <Table<Document> size="small" rowKey="id" dataSource={documents.data?.items ?? []}
          loading={documents.isPending} pagination={false} scroll={{ x: 650 }}
          columns={[
            { title: '名称', key: 'name', render: (_, item) => <Button type="link" onClick={(event) => {
              detailOrigin.current = event.currentTarget;
              setSelected(item.id);
            }}>{item.name}</Button> },
            ...(!personal ? [{ title: '状态', key: 'status', render: (_: unknown, item: Document) => <Tag color={states[item.status].color}>
              {item.processing_expired ? '处理中断' : states[item.status].label}</Tag> },
            { title: '可见范围', key: 'visibility', render: (_: unknown, item: Document) => accessLabels[item.visibility] },
            { title: '内容版本', dataIndex: 'content_version' }] : [
              { title: '类型', key: 'file_type', render: (_: unknown, item: Document) => item.file_type.toUpperCase() },
            ]),
            { title: personal ? '更新时间' : '上传时间', key: 'created_at', render: (_, item) => localTime(personal ? item.updated_at : item.created_at) },
            ...(personal ? [{ title: '操作', key: 'favorite', render: (_: unknown, item: Document) =>
              <Button type="text" aria-pressed={!!item.favorite} loading={pending} onClick={() => void mutate(() =>
                api('/sales/preferences/document/' + item.id, 'PUT', { action: item.favorite ? 'unfavorite' : 'favorite' }))}>
                {item.favorite ? '取消收藏' : '收藏'}
              </Button> }] : []),
          ]} />
        <Space className="ai-table-actions">
          {after && <Button onClick={() => setAfter(undefined)}>返回首页</Button>}
          {documents.data?.next_cursor && <Button onClick={() => setAfter(documents.data?.next_cursor ?? undefined)}>下一页</Button>}
        </Space>
      </Card>
    </div>
    <Drawer title={row?.name ?? '文档详情'} aria-label={row?.name ?? '文档详情'}
      rootClassName={personal ? 'glass-document-drawer' : undefined} open={open} onClose={closeDetail}
      drawerRender={personal ? (panel) => <div className="glass-document-detail" ref={detailSurface}>{panel}</div> : undefined}
      footer={personal && (documents.data?.items.length ?? 0) > 1 && <nav className="glass-detail-strip" aria-label="切换文档">
        {documents.data?.items.map((item) => <Button key={item.id} size="small" type={item.id === selected ? 'primary' : 'default'}
          aria-current={item.id === selected ? 'true' : undefined} onClick={() => {
            if (!closingDetail.current && item.id !== selected) setSelected(item.id);
          }}>{item.name}</Button>)}
      </nav>} width="min(736px, 100vw)">
      {detail.error && <Failure error={detail.error} retry={() => void detail.refetch()} />}
      {open && detail.isPending && <Skeleton active />}
      {row && <>
        {personal && <Link className="ant-btn ant-btn-default" to={'/sales/ai-assistant?' + new URLSearchParams({
          mode: 'knowledge', document_id: row.id, ...(query.trim() ? { question: query.trim() } : {}),
        })}>问这份资料</Link>}
        <Descriptions column={1} items={[
          { key: 'status', label: '状态', children: row.processing_expired ? '处理中断，可重新处理' : states[row.status].label },
          { key: 'visibility', label: '可见范围', children: accessLabels[row.visibility] },
          { key: 'created_at', label: '上传时间', children: localTime(row.created_at) },
          { key: 'type', label: '类型与大小', children: row.file_type.toUpperCase() + ' · ' + row.size_bytes + ' 字节' },
          { key: 'version', label: '内容版本及分块数', children: row.content_version + ' · ' + row.chunk_count },
          { key: 'embedding', label: '向量模型', children: row.embedding_model ? row.embedding_model + ' · ' + row.embedding_dimension + ' 维' : '—' },
          { key: 'id', label: '文档 ID', children: <Typography.Text copyable>{row.id}</Typography.Text> },
          ...(admin ? [
            { key: 'hash', label: 'SHA-256', children: <Typography.Text copyable>{row.sha256}</Typography.Text> },
            { key: 'uploader', label: '上传人 ID', children: row.uploaded_by },
          ] : []),
        ]} />
        {row.error_message && <Alert showIcon type="warning" message={row.error_message} />}
        {error && <Alert showIcon type="error" message={error} />}
        {admin && <Space wrap className="ai-table-actions">
          {row.status !== 'archived' && row.status !== 'deleting' && <>
            <Button loading={pending} disabled={row.status === 'processing' && !row.processing_expired}
              onClick={() => void mutate(() => api('/documents/' + row.id + '/reprocess', 'POST', { version: row.version }))}>重新处理</Button>
            <Popconfirm title="归档后将停止检索该文档" onConfirm={() =>
              mutate(() => api('/documents/' + row.id + '/archive', 'POST', { version: row.version }))}>
              <Button loading={pending}>归档</Button>
            </Popconfirm>
          </>}
          {(row.status === 'archived' || row.status === 'deleting') && <Popconfirm title="永久删除原始文件和全部分块？"
            onConfirm={() => mutate(async () => {
              await api('/documents/' + row.id, 'DELETE', { version: row.version });
              setHits((previous) => previous?.filter((hit) => hit.document_id !== row.id));
              setSelected(undefined);
            })}>
            <Button danger loading={pending}>{row.status === 'deleting' ? '重试清理' : '永久删除'}</Button>
          </Popconfirm>}
        </Space>}
      </>}
    </Drawer>
    <SourceDrawer source={source ? { ...source, kind: 'knowledge', title: source.name } : null} close={() => setSource(undefined)} />
  </div>;
}
