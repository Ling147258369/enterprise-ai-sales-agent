import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Alert, Avatar, Button, Descriptions, Drawer, Dropdown, Layout, Menu, Modal, Result, Select, Space, Spin, Tag, Typography } from 'antd';
import { TeamOutlined, FundOutlined, CheckSquareOutlined, UserOutlined, ExperimentOutlined, BookOutlined,
  CalendarOutlined, DashboardOutlined, InboxOutlined, LineChartOutlined, TrophyOutlined } from '@ant-design/icons';
import { api, ApiError, setCsrf, User } from './api/client';
import { Login } from './pages/Login';
import { EntityPage } from './pages/EntityPage';
import { CustomerDetail } from './pages/CustomerDetail';
import { SalesWorkbench } from './pages/SalesWorkbench';
import { KnowledgeLibrary } from './pages/KnowledgeLibrary';
import { SalesWorkflow } from './pages/SalesWorkflow';
import { ApprovalCenter } from './pages/ApprovalCenter';
import { Failure } from './components/Feedback';
import { GlassDock, GlassNavigation } from './components/GlassNavigation';
import { ManagementActivities, ManagementDashboard, ManagementNotifications, ManagementPipeline, ManagementTeam } from './pages/Management';
import { ManagementSearch } from './components/ManagementSearch';
import { SalesLayout } from './pages/SalesLayout';
import { SalesDashboard, SalesPerformance } from './pages/SalesDashboard';
import { SalesRecords } from './pages/SalesRecords';

const managerNav = [
  { label: '工作空间', children: [
    { key: '/management', name: '经营工作台', icon: <DashboardOutlined /> },
    { key: '/workbench', name: 'AI 管理助手', icon: <ExperimentOutlined /> },
  ] },
  { label: '销售管理', children: [
    { key: '/management/team', name: '销售团队', icon: <TeamOutlined /> },
    { key: '/customers', name: '客户管理', icon: <UserOutlined /> },
    { key: '/management/pool', name: '客户公海', icon: <InboxOutlined /> },
    { key: '/opportunities', name: '商机管理', icon: <FundOutlined /> },
    { key: '/management/activities', name: '销售活动', icon: <CalendarOutlined /> },
  ] },
  { label: '经营管理', children: [
    { key: '/management/performance', name: '目标与业绩', icon: <TrophyOutlined /> },
    { key: '/management/analytics', name: '经营分析', icon: <LineChartOutlined /> },
    { key: '/approvals', name: '审批中心', icon: <CheckSquareOutlined /> },
  ] },
];
const managerPages = managerNav.flatMap(({ children }) => children);

async function currentUser() {
  const user = await api<User>('/auth/me');
  setCsrf(user.csrf_token ?? '');
  return user;
}

export function App() {
  const client = useQueryClient();
  const location = useLocation();
  const [logoutError, setLogoutError] = useState<unknown>();
  const [loggingOut, setLoggingOut] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const me = useQuery({ queryKey: ['me'], queryFn: currentUser, retry: false });
  const refetchUser = me.refetch;

  useEffect(() => {
    function expire() {
      setCsrf('');
      client.removeQueries({ queryKey: ['crm'] });
      client.removeQueries({ queryKey: ['ai'] });
      void refetchUser();
    }
    window.addEventListener('session-expired', expire);
    return () => window.removeEventListener('session-expired', expire);
  }, [client, refetchUser]);

  async function loggedIn() {
    client.removeQueries({ queryKey: ['crm'] });
    client.removeQueries({ queryKey: ['ai'] });
    await refetchUser({ throwOnError: true });
  }

  async function logout() {
    setLoggingOut(true);
    setLogoutError(undefined);
    try {
      await api('/auth/logout', 'POST');
      setAssistantOpen(false);
      setAccountOpen(false);
      setCsrf('');
      await refetchUser();
      client.removeQueries({ queryKey: ['crm'] });
      client.removeQueries({ queryKey: ['ai'] });
    } catch (error) {
      setLogoutError(error);
    } finally {
      setLoggingOut(false);
    }
  }

  if (me.isPending) return <div className="loading"><Spin tip="恢复登录状态"><div /></Spin></div>;
  if (me.error) {
    if (me.error instanceof ApiError && me.error.status === 401) return <Login onLogin={loggedIn} />;
    return <div className="loading"><Failure error={me.error} retry={() => void refetchUser()} /></div>;
  }
  const user = me.data;
  if (user.role === 'sales') {
    const search = new URLSearchParams(location.search);
    const assistantKey = user.id + [search.get('customer_id'), search.get('entity_id'), search.get('mode'),
      search.get('question'), search.get('focus_mode'), search.get('document_id')].join('|');
    return <SalesLayout actor={user} logout={logout} loggingOut={loggingOut} logoutError={logoutError}>
      <Routes>
        <Route path="/" element={<Navigate replace to="/sales/dashboard" />} />
        <Route path="/sales" element={<Navigate replace to="/sales/dashboard" />} />
        <Route path="/sales/dashboard" element={<SalesDashboard actor={user} />} />
        <Route path="/sales/ai-assistant" element={<SalesWorkbench key={assistantKey} actor={user} />} />
        <Route path="/sales/customers" element={<EntityPage key="sales-customers" kind="customers" actor={user} />} />
        <Route path="/sales/customers/:id" element={<CustomerDetail actor={user} />} />
        <Route path="/sales/opportunities" element={<EntityPage key="sales-opportunities" kind="opportunities" actor={user} />} />
        <Route path="/sales/activities" element={<SalesRecords key="activities" kind="activities" actor={user} />} />
        <Route path="/sales/tasks" element={<SalesRecords key="tasks" kind="tasks" actor={user} />} />
        <Route path="/sales/knowledge" element={<KnowledgeLibrary key={user.id} admin={false} personal />} />
        <Route path="/sales/performance" element={<SalesPerformance actor={user} />} />
        <Route path="/customers" element={<EntityPage kind="customers" actor={user} />} />
        <Route path="/customers/:id" element={<CustomerDetail actor={user} />} />
        <Route path="/opportunities" element={<EntityPage kind="opportunities" actor={user} />} />
        <Route path="/tasks" element={<EntityPage kind="tasks" actor={user} />} />
        <Route path="/workbench" element={<SalesWorkbench key={assistantKey} actor={user} />} />
        <Route path="/knowledge" element={<KnowledgeLibrary key={user.id} admin={false} />} />
        <Route path="/visit-preparation" element={<SalesWorkflow key={user.id + '-visit'} visit />} />
        <Route path="/sales-followup" element={<SalesWorkflow key={user.id + '-followup'} visit={false} />} />
        <Route path="/approvals" element={<ApprovalCenter key={user.id} />} />
        <Route path="/management/*" element={<Result status="403" title="仅销售主管可访问" />} />
        <Route path="/users" element={<Result status="403" title="无用户管理权限" />} />
        <Route path="/future" element={<Navigate replace to="/sales/ai-assistant" />} />
        <Route path="*" element={<Result status="404" title="页面不存在" />} />
      </Routes>
    </SalesLayout>;
  }
  const admin = user.role === 'admin';
  const manager = user.role === 'manager';
  const nav = admin ? [{ key: '/users', icon: <UserOutlined />, name: '用户管理' }] : [
    { key: '/customers', icon: <TeamOutlined />, name: '客户管理' },
    { key: '/opportunities', icon: <FundOutlined />, name: '销售商机' },
    { key: '/tasks', icon: <CheckSquareOutlined />, name: '跟进任务' },
  ];
  nav.push({ key: '/workbench', icon: <ExperimentOutlined />, name: 'AI 销售工作台' });
  if (!admin) nav.push({ key: '/approvals', icon: <CheckSquareOutlined />, name: '审批中心' });
  nav.push({ key: '/knowledge', icon: <BookOutlined />, name: '企业产品知识库' });
  const path = '/' + location.pathname.split('/')[1];
  const active = ['/visit-preparation', '/sales-followup'].includes(path) ? '/workbench'
    : location.pathname === '/management/pipeline' ? '/opportunities'
      : path === '/management' ? location.pathname : path;
  const managerPage = managerPages.find(({ key }) => key === active);
  const customerContext = path === '/customers' ? location.pathname.split('/')[2] : undefined;
  const noCrmPermission = <Result status="403" title="管理员无 CRM 正文访问权限" />;
  const managerOnly = (page: React.ReactNode) => manager ? page : <Result status="403" title="仅销售主管可访问" />;
  const navItem = ({ key, icon, name }: (typeof nav)[number]) => ({
    key, icon, label: <Link to={key} aria-current={active === key ? 'page' : undefined}>{name}</Link>,
  });
  return <Layout className={manager ? 'shell management-shell glass-app has-glass-dock' : 'shell glass-app'}>
    <Layout.Sider width={232} breakpoint="lg" collapsedWidth={64} theme="light" collapsible={manager}>
      <div className="brand sidebar-brand">S <span>Sales Copilot AI<small>澄远企业服务</small></span></div>
      {!manager && <div className="nav-caption">销售工作空间</div>}
      <GlassNavigation active={active}><Menu mode="inline" selectedKeys={[active]} items={manager
        ? managerNav.map(({ label, children }) => ({ key: label, type: 'group', label, children: children.map(navItem) }))
        : nav.map(navItem)} /></GlassNavigation>
      <div className="sidebar-foot">Sales Copilot AI</div>
    </Layout.Sider>
    <Layout className="workspace">
      <Layout.Header className="topbar">
        <Typography.Text>{manager ? '企业销售 / ' + (managerPage?.name ?? '工作空间') : '企业销售 / CRM'}</Typography.Text>
        {manager && <ManagementSearch actor={user} pages={managerPages} />}
        <Space wrap>
          {manager && <Select aria-label="授权团队" value="direct"
            options={[{ value: 'direct', label: '直属团队' }]} />}
          {manager && <ManagementNotifications actor={user} />}
          {manager && <Button icon={<ExperimentOutlined />} onClick={() => setAssistantOpen(true)}>AI 助手</Button>}
          {manager ? <Dropdown trigger={['click']} menu={{ items: [
            { key: 'profile', label: '个人资料', onClick: () => setAccountOpen(true) },
            { key: 'logout', label: '退出登录', disabled: loggingOut, onClick: () => void logout() },
          ] }}>
            <Button aria-label="主管账号菜单" type="text">
              <Avatar size={24}>{user.display_name.slice(0, 1)}</Avatar>{user.display_name}
            </Button>
          </Dropdown> : <>
            <Tag>{admin ? '管理员' : '销售人员'}</Tag><span>{user.display_name}</span>
            <Button loading={loggingOut} onClick={() => void logout()}>退出登录</Button>
          </>}
        </Space>
      </Layout.Header>
      <Layout.Content className="content">
        {logoutError !== undefined && <Failure error={logoutError} retry={() => void logout()} />}
        <Routes>
          <Route path="/" element={<Navigate replace to={admin ? '/users' : manager ? '/management' : '/customers'} />} />
          <Route path="/management" element={managerOnly(<ManagementDashboard actor={user} />)} />
          <Route path="/management/team" element={managerOnly(<ManagementTeam actor={user} />)} />
          <Route path="/management/pool" element={managerOnly(<Result title="客户公海待接入"
            subTitle="现有客户必须有负责人。公海分配、回收与流转规则需要确认。" />)} />
          <Route path="/management/activities" element={managerOnly(<ManagementActivities actor={user} />)} />
          <Route path="/management/analytics" element={managerOnly(<ManagementDashboard actor={user} mode="analytics" />)} />
          <Route path="/management/performance" element={managerOnly(<ManagementDashboard actor={user} mode="performance" />)} />
          <Route path="/management/pipeline" element={managerOnly(<ManagementPipeline actor={user} />)} />
          <Route path="/sales/*" element={<Result status="403" title="仅销售人员可访问" />} />
          <Route path="/users" element={admin ? <EntityPage kind="users" actor={user} /> : <Result status="403" title="无用户管理权限" />} />
          <Route path="/customers" element={admin ? noCrmPermission : <EntityPage kind="customers" actor={user} />} />
          <Route path="/customers/:id" element={admin ? noCrmPermission : <CustomerDetail actor={user} />} />
          <Route path="/opportunities" element={admin ? noCrmPermission : <EntityPage kind="opportunities" actor={user} />} />
          <Route path="/tasks" element={admin ? noCrmPermission : <EntityPage kind="tasks" actor={user} />} />
          <Route path="/workbench" element={<>
            {manager && <Alert type="info" showIcon message="支持客户分析、知识问答、拜访准备和会议跟进。团队经营分析待接入。" />}
            <SalesWorkbench key={user.id + (new URLSearchParams(location.search).get('customer_id') ?? '')} actor={user} />
          </>} />
          <Route path="/knowledge" element={<KnowledgeLibrary key={user.id} admin={admin} />} />
          <Route path="/visit-preparation" element={admin ? noCrmPermission : <SalesWorkflow key={user.id + '-visit'} visit />} />
          <Route path="/sales-followup" element={admin ? noCrmPermission : <SalesWorkflow key={user.id + '-followup'} visit={false} />} />
          <Route path="/approvals" element={admin ? noCrmPermission : <>
            {manager && <Alert type="info" showIcon message="这里显示本人发起的 AI 确认与执行记录。团队业务审批队列待接入。" />}
            <ApprovalCenter key={user.id} />
          </>} />
          <Route path="/future" element={<Navigate replace to="/workbench" />} />
          <Route path="*" element={<Result status="404" title="页面不存在" />} />
        </Routes>
        {manager && <Drawer title="AI 管理助手" width="min(880px, 100vw)" open={assistantOpen}
          destroyOnClose onClose={() => setAssistantOpen(false)}>
          <Alert type="info" showIcon message="团队和成员级 AI 分析待接入" />
          <SalesWorkbench key={user.id + (customerContext ?? '')} actor={user} embedded contextCustomerId={customerContext} />
        </Drawer>}
        {manager && <Modal title="个人资料" open={accountOpen} onCancel={() => setAccountOpen(false)} footer={null}>
          <Descriptions column={1} items={[
            { key: 'name', label: '姓名', children: user.display_name },
            { key: 'email', label: '邮箱', children: user.email },
            { key: 'role', label: '角色', children: '销售主管' },
          ]} />
        </Modal>}
      </Layout.Content>
      {manager && <GlassDock active={active} shortcuts={[
        { label: '经营工作台', icon: <DashboardOutlined />, to: '/management' },
        { label: '审批中心', icon: <CheckSquareOutlined />, to: '/approvals' },
        { label: '打开 AI 管理助手', icon: <ExperimentOutlined />, onClick: () => setAssistantOpen(true), expanded: assistantOpen },
      ]} />}
    </Layout>
  </Layout>;
}
