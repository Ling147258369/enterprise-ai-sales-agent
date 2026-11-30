import { useState } from 'react';
import { Avatar, Button, Descriptions, Drawer, Dropdown, Layout, Menu, Modal, Space } from 'antd';
import { BellOutlined, BookOutlined, CalendarOutlined, CheckSquareOutlined, DashboardOutlined,
  ExperimentOutlined, FundOutlined, LogoutOutlined, MenuFoldOutlined, TrophyOutlined, UserOutlined } from '@ant-design/icons';
import { Link, useLocation } from 'react-router-dom';
import type { User } from '../api/client';
import { ManagementSearch } from '../components/ManagementSearch';
import { Failure } from '../components/Feedback';
import { GlassDock, GlassNavigation } from '../components/GlassNavigation';
import { SalesWorkbench } from './SalesWorkbench';
import './sales.css';

const groups = [
  { label: '工作空间', items: [
    { key: '/sales/dashboard', name: '个人工作台', icon: <DashboardOutlined /> },
    { key: '/sales/ai-assistant', name: 'AI 销售助手', icon: <ExperimentOutlined /> },
  ] },
  { label: '客户与业务', items: [
    { key: '/sales/customers', name: '我的客户', icon: <UserOutlined /> },
    { key: '/sales/opportunities', name: '我的商机', icon: <FundOutlined /> },
    { key: '/sales/activities', name: '拜访与跟进', icon: <CalendarOutlined /> },
    { key: '/sales/tasks', name: '我的任务', icon: <CheckSquareOutlined /> },
  ] },
  { label: '业务支持', items: [
    { key: '/sales/knowledge', name: '产品知识库', icon: <BookOutlined /> },
    { key: '/sales/performance', name: '个人业绩', icon: <TrophyOutlined /> },
  ] },
];
const pages = groups.flatMap((group) => group.items);
const aliases: Record<string, string> = {
  customers: 'customers', opportunities: 'opportunities', tasks: 'tasks',
  workbench: 'ai-assistant', knowledge: 'knowledge', approvals: 'ai-assistant',
  'visit-preparation': 'activities', 'sales-followup': 'activities',
};

export function SalesLayout({ actor, logout, loggingOut, logoutError, children }: {
  actor: User; logout: () => Promise<void>; loggingOut: boolean; logoutError: unknown; children: React.ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [assistant, setAssistant] = useState(false);
  const [profile, setProfile] = useState(false);
  const location = useLocation();
  const [, root, section, id] = location.pathname.split('/');
  const active = '/sales/' + (root === 'sales' ? section : aliases[root] ?? 'dashboard');
  const params = new URLSearchParams(location.search);
  const focus = params.get('focus');
  const focusKind = ['opportunities', 'tasks', 'activities'].find((kind) => active === '/sales/' + kind);
  const assistantEntity = params.get('entity');
  const assistantId = params.get('entity_id');
  const document = active === '/sales/knowledge' ? params.get('document_id') ?? undefined : undefined;
  const entity = focus && focusKind ? { kind: focusKind, id: focus }
    : active === '/sales/customers' && params.get('contact_id')
      ? { kind: 'contacts', id: params.get('contact_id')! }
      : active === '/sales/customers' && (id || (root === 'customers' && section))
        ? { kind: 'customers', id: id || section }
        : params.get('activity_id') ? { kind: 'activities', id: params.get('activity_id')! }
          : assistantEntity && assistantId ? { kind: assistantEntity, id: assistantId }
            : params.get('customer_id') ? { kind: 'customers', id: params.get('customer_id')! } : undefined;
  return <Layout className="shell sales-shell glass-app has-glass-dock">
    <Layout.Sider className="sales-sidebar" theme="light" width={220} collapsedWidth={56} breakpoint="lg"
      collapsed={collapsed} onBreakpoint={setCollapsed}>
      <Link className="sales-wordmark" to="/sales/dashboard" aria-label="Sales Copilot AI 主页">
        <span className="sales-logo">S</span>{!collapsed && <span>Sales Copilot AI</span>}
      </Link>
      <GlassNavigation active={active}><Menu mode="inline" inlineCollapsed={collapsed} selectedKeys={[active]} items={groups.map((group) => ({
        type: 'group', key: group.label, label: collapsed ? undefined : group.label, children: group.items.map((item) => ({
          key: item.key, icon: item.icon, label: <Link to={item.key} aria-current={active === item.key ? 'page' : undefined}
            onClick={() => setAssistant(false)}>{item.name}</Link>,
        })),
      }))} /></GlassNavigation>
      <div className="sales-sidebar-footer">
        <Button type="text" icon={<LogoutOutlined />} loading={loggingOut} aria-label="退出登录"
          onClick={() => void logout()}>{collapsed ? null : '退出登录'}</Button>
      </div>
    </Layout.Sider>
    <Layout className="workspace">
      <Layout.Header className="sales-topbar">
        <div className="sales-breadcrumb">
          <Button type="text" icon={<MenuFoldOutlined />} aria-label={collapsed ? '展开导航' : '收起导航'}
            aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)} />
          <span>{pages.find((page) => page.key === active)?.name}</span>
        </div>
        <ManagementSearch actor={actor} pages={pages} />
        <Space size={8}>
          <Link className="ant-btn ant-btn-text sales-icon-link" aria-label="待确认事项" to="/approvals?status=pending"
            onClick={() => setAssistant(false)}><BellOutlined /></Link>
          <Button className="sales-ai-toggle" icon={<ExperimentOutlined />} aria-label="打开 AI 销售助手"
            onClick={() => setAssistant(true)}>AI 助手</Button>
          <Dropdown trigger={['click']} menu={{ items: [
            { key: 'profile', label: '个人资料', onClick: () => setProfile(true) },
            { key: 'logout', label: '退出登录', disabled: loggingOut, onClick: () => void logout() },
          ] }}>
            <Button type="text" aria-label="个人菜单"><Avatar size={28}>{actor.display_name.slice(0, 1)}</Avatar></Button>
          </Dropdown>
        </Space>
      </Layout.Header>
      <Layout.Content className="content sales-content">
        {logoutError !== undefined && <Failure error={logoutError} retry={() => void logout()} />}
        {children}
      </Layout.Content>
      <GlassDock active={active} shortcuts={[
        { label: '个人工作台', icon: <DashboardOutlined />, to: '/sales/dashboard' },
        { label: '我的任务', icon: <CheckSquareOutlined />, to: '/sales/tasks' },
        { label: 'AI 销售助手', icon: <ExperimentOutlined />, onClick: () => setAssistant(true), expanded: assistant },
      ]} />
      <Drawer title="AI 销售助手" aria-label="AI 销售助手" rootClassName="sales-assistant-drawer" width="min(920px, 100vw)"
        open={assistant} destroyOnClose onClose={() => setAssistant(false)}>
        {assistant && <SalesWorkbench key={active + (entity?.id ?? document ?? '')} actor={actor} embedded
          businessEntity={entity} contextDocumentId={document} onNavigate={() => setAssistant(false)} />}
      </Drawer>
      <Modal title="个人资料" open={profile} onCancel={() => setProfile(false)} footer={null}>
        <Descriptions column={1} items={[
          { key: 'name', label: '姓名', children: actor.display_name },
          { key: 'email', label: '邮箱', children: actor.email },
        ]} />
      </Modal>
    </Layout>
  </Layout>;
}
