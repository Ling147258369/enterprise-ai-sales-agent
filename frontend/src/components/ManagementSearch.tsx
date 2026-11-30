import { useEffect, useState } from 'react';
import { Select } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, type Page, type User } from '../api/client';
import { useOwnerOptions } from '../pages/EntityPage';

export function ManagementSearch({ actor, pages }: { actor: User; pages: { key: string; name: string }[] }) {
  const navigate = useNavigate();
  const owners = useOwnerOptions(actor);
  const prefix = actor.role === 'sales' ? '/sales' : '';
  const [input, setInput] = useState('');
  const [term, setTerm] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(input.trim().slice(0, 200)), 250);
    return () => window.clearTimeout(timer);
  }, [input]);
  const searches = useQuery({
    queryKey: ['crm', 'management-search', actor.id, term],
    queryFn: () => Promise.all(['customers', 'opportunities'].map((kind) =>
      api<Page>('/' + kind + '?' + new URLSearchParams({ q: term, limit: '6' })))),
    enabled: Boolean(term),
  });
  const [customers, opportunities] = term && term === input.trim() ? searches.data ?? [] : [];
  const matches = (value: string) => value.toLowerCase().includes(input.trim().toLowerCase());
  return <Select className="manager-search" aria-label="全局搜索" placeholder="搜索客户、商机或页面"
    showSearch filterOption={false} searchValue={input} value={null} onSearch={setInput}
    loading={Boolean(input.trim()) && searches.isFetching}
    notFoundContent={searches.isError ? '业务搜索暂不可用' : '没有匹配结果'}
    options={[
      { label: '页面', options: pages.filter(({ name }) => matches(name)).map(({ key, name }) => ({ value: key, label: name })) },
      { label: '成员', options: actor.role === 'manager' && input.trim() ? (owners.data ?? []).filter(({ label, value }) => value !== actor.id && matches(label))
        .slice(0, 6).map(({ value, label }) => ({ value: '/management/team?member=' + value, label })) : [] },
      { label: '客户', options: customers?.items.map(({ id, name }) => ({ value: prefix + '/customers/' + id, label: String(name) })) ?? [] },
      { label: '商机', options: opportunities?.items.map(({ id, title }) => ({
        value: prefix + '/opportunities?' + new URLSearchParams({ q: String(title), focus: id }), label: String(title),
      })) ?? [] },
    ].filter(({ options }) => options.length)}
    onSelect={(url) => { if (url) { setInput(''); navigate(url); } }} />
}
