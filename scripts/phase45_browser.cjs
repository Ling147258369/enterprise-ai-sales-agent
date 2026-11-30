// Run against a disposable, migrated and seeded instance.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { chromium } = require(process.env.PHASE45_PLAYWRIGHT || 'playwright');

const base = process.env.PHASE45_FRONTEND || 'http://127.0.0.1:5179';
const output = path.resolve(process.env.PHASE45_SCREENSHOTS || path.join('data', 'phase45-screenshots'));
const password = process.env.DEMO_PASSWORD;
const realAI = process.env.PHASE45_REAL_AI === '1';
const phase46 = process.env.PHASE46_BROWSER === '1';
assert(password, 'Configure the password for the disposable demo environment');
fs.mkdirSync(output, { recursive: true });

async function request(page, endpoint, method = 'GET', payload, expected = 200) {
  const result = await page.evaluate(async ({ endpoint, method, payload }) => {
    const headers = {};
    if (method !== 'GET') {
      const me = await fetch('/api/v1/auth/me').then((response) => response.json());
      headers['X-CSRF-Token'] = me.data.csrf_token;
      headers['Content-Type'] = 'application/json';
    }
    const response = await fetch('/api/v1' + endpoint, {
      method, headers, ...(payload ? { body: JSON.stringify(payload) } : {}),
    });
    const result = await response.json();
    return { status: response.status, data: result.data };
  }, { endpoint, method, payload });
  assert.equal(result.status, expected, endpoint);
  return result.data;
}

async function login(page, alias, expectedPath) {
  await page.goto(base);
  await page.getByLabel('邮箱').fill(alias === 'sales1' ? alias : alias + '@sales-copilot.example.com');
  await page.getByLabel('密码').fill(password);
  await page.getByRole('button', { name: /^登录$/ }).click();
  await page.waitForURL(base + expectedPath);
}

async function screenshot(page, route, ready, name) {
  await page.goto(base + route);
  await ready(page).first().waitFor();
  await page.screenshot({ path: path.join(output, name + '.png'), animations: 'disabled' });
}

async function prepareKnowledge(browser) {
  const admin = await browser.newPage();
  try {
    await login(admin, 'admin', '/users');
    const probe = await request(admin, '/ai/config/check', 'POST');
    assert(probe.chat.ok && probe.embedding.ok, 'Model probe failed');
    const documentId = await admin.evaluate(async () => {
      const me = await fetch('/api/v1/auth/me').then((response) => response.json());
      const body = new FormData();
      body.append('file', new File(['Atlas 支持本地部署。'], 'atlas-test.txt', { type: 'text/plain' }));
      const response = await fetch('/api/v1/documents', {
        method: 'POST', headers: { 'X-CSRF-Token': me.data.csrf_token }, body,
      });
      if (response.status !== 202) throw new Error('Test knowledge upload failed');
      return (await response.json()).data.id;
    });
    const deadline = Date.now() + 40_000;
    while (Date.now() < deadline) {
      const snapshot = await request(admin, '/documents/' + documentId);
      if (snapshot.status === 'ready') return;
      assert.notEqual(snapshot.status, 'failed', snapshot.error_code);
      await new Promise((resolve) => setTimeout(resolve, 600));
    }
    throw new Error('Test knowledge processing did not complete');
  } finally {
    await admin.close();
  }
}

async function completeRun(page, payload, expected = 'completed') {
  let run;
  for (let attempt = 0; attempt < 2; attempt++) {
    run = await request(page, '/agent/runs', 'POST', payload, 202);
    const deadline = Date.now() + 90_000;
    while (['pending', 'running'].includes(run.status) && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 650));
      run = await request(page, '/agent/runs/' + run.id);
    }
    if (!['MODEL_FAILED', 'MODEL_TIMEOUT'].includes(run.error_code)) break;
  }
  assert.equal(run.status, expected, run.error_code ?? payload.intent);
  return run;
}

async function salesWorkspace(page, manager, customer, visit, task, actor) {
  const salesOutput = path.resolve(process.env.PHASE46_SCREENSHOTS || path.join('data', 'phase46-screenshots'));
  fs.mkdirSync(salesOutput, { recursive: true });
  const take = async (route, title, name, ready) => {
    await page.goto(base + '/sales/' + route);
    await page.getByRole('heading', { name: title, exact: true }).waitFor();
    if (ready) await ready();
    await page.screenshot({ path: path.join(salesOutput, name + '.png'), animations: 'disabled' });
  };
  await page.bringToFront();
  await take('dashboard', actor.display_name + '，你好', '01-dashboard', () =>
    page.getByText('最近动态', { exact: true }).waitFor());
  await take('ai-assistant', 'AI 销售助手', '02-assistant', () =>
    page.getByRole('textbox', { name: '销售问题' }).waitFor());
  await take('customers', '我的客户', '03-customers', () =>
    page.getByRole('link', { name: customer.name, exact: true }).first().waitFor());
  await page.getByRole('button', { name: '新建客户' }).click();
  const editor = page.getByRole('dialog', { name: '新建客户' });
  await editor.getByLabel('客户名称').fill('Phase 4.6 浏览器验收客户');
  await editor.getByRole('button', { name: '保存' }).click();
  await page.getByRole('link', { name: 'Phase 4.6 浏览器验收客户' }).click();
  await page.getByRole('button', { name: '新建联系人' }).click();
  const contact = page.getByRole('dialog', { name: '新建联系人' });
  await contact.getByLabel('联系人姓名').fill('验收联系人');
  await contact.getByRole('button', { name: '保存' }).click();
  await page.getByRole('link', { name: '验收联系人' }).waitFor();
  await page.screenshot({ path: path.join(salesOutput, '10-customer-detail.png'), animations: 'disabled' });
  await page.getByRole('button', { name: '打开 AI 销售助手' }).click();
  const assistant = page.locator('.sales-assistant-drawer').getByRole('dialog');
  await assistant.getByRole('link', { name: 'Phase 4.6 浏览器验收客户', exact: true }).waitFor();
  await assistant.locator('.ant-drawer-close').click();

  const newDeal = await request(page, '/opportunities', 'POST', {
    customer_id: customer.id, title: '浏览器看板推进', amount: '45000',
  }, 201);
  await take('opportunities?view=board', '我的商机', '04-opportunities', () =>
    page.locator('.sales-deal-card').filter({ hasText: '浏览器看板推进' }).waitFor());
  const dealCard = page.locator('.sales-deal-card').filter({ hasText: '浏览器看板推进' });
  await dealCard.dragTo(page.getByRole('region', { name: '方案沟通' }));
  await page.getByRole('region', { name: '方案沟通' }).getByRole('link', { name: '浏览器看板推进' }).waitFor();
  assert.equal((await request(manager, '/opportunities/' + newDeal.id)).stage, 'solution');
  await take('activities', '拜访与跟进', '05-activities', () =>
    page.getByRole('button', { name: '拜访计划', exact: true }).first().waitFor());
  await page.goto(base + '/sales/activities?focus=' + visit.id);
  await page.getByRole('dialog').getByRole('heading', { name: '会议纪要' }).waitFor();
  await take('tasks', '我的任务', '06-tasks', () => page.getByRole('button', { name: task.title }).waitFor());
  await page.goto(base + '/sales/tasks?focus=' + task.id);
  await page.getByRole('dialog').getByRole('heading', { name: '操作记录' }).waitFor();
  await take('knowledge', '产品知识库', '07-knowledge', () =>
    page.getByRole('link', { name: 'AI 知识问答' }).waitFor());
  if (realAI) {
    const docs = await request(page, '/documents');
    const document = docs.items.find(({ name }) => name === 'atlas-test.txt');
    assert(document);
    await request(page, '/sales/preferences/document/' + document.id, 'PUT', { action: 'favorite' });
    assert.equal((await request(page, '/documents?view=favorite')).items[0].id, document.id);
    const markViewed = page.waitForResponse((response) => response.url().includes('/sales/preferences/document/') && response.ok());
    await page.getByRole('button', { name: document.name }).click();
    await page.getByRole('link', { name: '问这份资料' }).waitFor();
    await markViewed;
    assert.equal((await request(page, '/documents?view=recent')).items[0].id, document.id);
  }
  await take('performance', '个人业绩', '08-performance', () =>
    page.getByText('¥125,000.00', { exact: true }).first().waitFor());
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + '/sales/dashboard');
  await page.getByRole('heading', { name: actor.display_name + '，你好' }).waitFor();
  await page.locator('.sales-sidebar.ant-layout-sider-collapsed').waitFor();
  await page.getByText('最近动态', { exact: true }).waitFor();
  const geometry = await page.evaluate(() => ({
    width: innerWidth, scroll: document.documentElement.scrollWidth,
    protruding: [...document.querySelectorAll('.sales-shell *')].filter((node) => node.getBoundingClientRect().right > innerWidth + 1)
      .slice(0, 6).map((node) => node.getAttribute('class')),
  }));
  assert(geometry.scroll <= geometry.width, 'Mobile dashboard overflow: ' + JSON.stringify(geometry));
  await page.setViewportSize({ width: 1440, height: 1000 });
  if (realAI) {
    const plan = await completeRun(page, { intent: 'customer_analysis', personal_focus: 'today', query: '根据今日任务安排优先级' });
    assert(plan.result.sections.some((section) => section.citations.some((citation) => citation.kind === 'crm')));
    const context = await completeRun(page, {
      intent: 'customer_analysis', query: '分析当前客户的需求与沟通重点', context_kind: 'customers', context_id: customer.id,
    });
    assert.equal(context.customer_id, customer.id);
    const history = '/sales/preferences/conversation/' + context.conversation_id;
    await request(page, history, 'PUT', { action: 'archive' });
    assert((await request(page, '/agent/runs?history=archived')).items.some(({ id }) => id === context.id));
    assert(!(await request(page, '/agent/runs')).items.some(({ id }) => id === context.id));
    await request(page, history, 'PUT', { action: 'restore' });
    assert((await request(page, '/agent/runs')).items.some(({ id }) => id === context.id));
    const openVisit = await request(page, '/activities', 'POST', {
      customer_id: customer.id, type: 'visit', content: '待应用 AI 方案', occurred_at: new Date().toISOString(),
    }, 201);
    const prepared = await completeRun(page, {
      intent: 'visit_preparation', customer_id: customer.id, query: '准备围绕 Atlas 本地部署的客户拜访',
      visit: { objective: '确认部署需求和验收标准' },
    });
    await page.goto(base + '/visit-preparation?' + new URLSearchParams({
      customer_id: customer.id, activity_id: openVisit.id, run_id: prepared.id,
    }));
    await page.getByRole('link', { name: '确认并应用到这次拜访' }).click();
    const proposal = page.getByRole('dialog', { name: '编辑沟通记录' });
    const content = await proposal.getByLabel('沟通内容').inputValue();
    assert(content.includes('核心目标：'));
    const saved = page.waitForResponse((response) => response.url().endsWith('/activities/' + openVisit.id)
      && response.request().method() === 'PATCH' && response.ok());
    await proposal.getByRole('button', { name: '保存' }).click();
    await saved;
    assert.equal((await request(manager, '/activities/' + openVisit.id)).content, content);
    console.log('Phase 4.6 real daily plan, entity analysis, history persistence and applied visit plan passed.');
  }
  console.log('Phase 4.6 eight pages, customer/contact, contextual assistant, real drag and mobile geometry passed.');
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PHASE45_CHROME, headless: true });
  const errors = [];
  try {
    const manager = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const sales = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    for (const page of [manager, sales]) {
      page.on('pageerror', (error) => errors.push(error.message));
      page.on('console', (message) => {
        if (message.type() === 'error' && !message.text().includes('401') && !message.text().includes('404')) {
          errors.push(message.text());
        }
      });
    }
    await screenshot(manager, '/', (page) => page.locator('.sphere-frame[data-canvas-ready="true"]'), '01-login');
    const canvas = manager.locator('.sphere-canvas');
    const sphere = await canvas.evaluate((node) => node.toDataURL());
    await manager.waitForFunction((original) => document.querySelector('.sphere-canvas').toDataURL() !== original, sphere);
    await canvas.focus();
    await canvas.press('Enter');
    await manager.emulateMedia({ reducedMotion: 'reduce' });
    const frozenSphere = await canvas.evaluate((node) => node.toDataURL());
    await manager.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await canvas.evaluate((node) => node.toDataURL()), frozenSphere);
    await manager.emulateMedia({ reducedMotion: 'no-preference' });
    const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    await mobile.goto(base);
    await mobile.getByRole('heading', { name: '欢迎回来' }).waitFor();
    assert.equal(await mobile.locator('.sphere-frame').isVisible(), false);
    assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await mobile.close();
    await login(manager, 'manager', '/management');
    await login(sales, 'sales1', '/sales/dashboard');
    if (realAI) await prepareKnowledge(browser);
    const current = await request(sales, '/auth/me');
    const customers = await request(sales, '/customers');
    const customer = customers.items.find(({ name }) => name === '华星科技') ?? customers.items[0];
    const visit = await request(sales, '/activities', 'POST', {
      customer_id: customer.id, type: 'visit', content: '浏览器验收拜访计划', occurred_at: new Date().toISOString(),
    }, 201);
    await manager.goto(base + '/management/activities');
    await manager.bringToFront();
    const managerVisit = manager.locator(`tr[data-row-key="${visit.id}"]`)
      .getByRole('button', { name: '拜访计划', exact: true });
    await managerVisit.click();
    let updated = await request(sales, '/activities/' + visit.id + '/status', 'PATCH', {
      version: visit.version, status: 'in_progress',
    });
    const drawer = manager.getByRole('dialog');
    await drawer.getByText('进行中', { exact: true }).waitFor({ timeout: 20_000 });
    const note = realAI ? JSON.parse(fs.readFileSync(path.resolve('backend', 'tests', 'fixtures', 'phase4_eval.json'), 'utf8')).meeting_note
      : '浏览器验收拜访纪要。客户要求我方在三个工作日内提供私有化部署技术文档。客户预算尚未确定。';
    updated = await request(sales, '/activities/' + visit.id + '/status', 'PATCH', {
      version: updated.version, status: 'done', content: note,
    });
    assert.equal(updated.visit_result, note);
    assert.equal((await request(manager, '/activities/' + visit.id)).visit_result, updated.visit_result);
    await drawer.getByText(updated.visit_result, { exact: true }).waitFor({ timeout: 30_000 });
    if (realAI) {
      const run = await completeRun(sales, {
          intent: 'sales_followup', query: '私有化部署销售跟进', customer_id: customer.id,
          followup: { activity_id: visit.id, email_type: 'technical' },
      }, 'awaiting_approval');
      const proposals = await request(sales, '/approvals?' + new URLSearchParams({
        run_id: run.id, action_type: 'create_followup_task',
      }));
      assert(proposals.items.length, 'AI did not propose a follow-up task');
      const proposal = proposals.items[0];
      const { title, description, priority } = proposal.pending_payload;
      const confirmedInput = await request(sales, '/approvals/' + proposal.id, 'PATCH', {
        version: proposal.version, parameters: { title, description, priority, assignee_id: current.id,
          due_at: new Date(Date.now() + 3 * 86400000).toISOString() },
      });
      const approved = await request(sales, '/approvals/' + proposal.id + '/approve', 'POST', {
        version: confirmedInput.version, payload_hash: confirmedInput.payload_hash,
      });
      assert.equal(approved.status, 'executed');
      const linked = await request(manager, '/tasks?source_activity_id=' + visit.id);
      const written = linked.items.find(({ id }) => id === approved.execution_result.id);
      assert.equal(written?.origin, 'ai');
      await drawer.getByText(written.title + ' · 待处理 · AI 审批写回', { exact: true }).waitFor({ timeout: 30_000 });
      console.log('Phase 4.5 passed real provider visit-to-approval-to-manager task visibility.');
    }
    const task = await request(manager, '/tasks', 'POST', {
      customer_id: customer.id, source_activity_id: visit.id, title: '浏览器验收后续任务',
      assignee_id: current.id, due_at: new Date().toISOString(),
    }, 201);
    assert.equal((await request(sales, '/tasks/' + task.id)).id, task.id);
    const before = await request(manager, '/management/summary');
    const started = await request(sales, '/tasks/' + task.id + '/status', 'PATCH', {
      version: task.version, status: 'in_progress',
    });
    await request(sales, '/tasks/' + task.id + '/status', 'PATCH', { version: started.version, status: 'done' });
    const after = await request(manager, '/management/summary');
    assert.equal(after.pending[current.id] ?? 0, before.pending[current.id] - 1);
    await manager.reload();
    await managerVisit.click();
    await manager.getByRole('dialog').getByText(updated.visit_result, { exact: true }).waitFor();
    assert.equal((await request(manager, '/activities/' + visit.id)).version, updated.version);
    const month = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()).slice(0, 7) + '-01';
    const leader = await request(manager, '/auth/me');
    await request(manager, '/management/goals/' + leader.id + '/' + month, 'PUT', { version: 0, amount: '260000' });
    if (phase46) await request(manager, '/management/goals/' + current.id + '/' + month, 'PUT', { version: 0, amount: '160000' });
    let deal = await request(sales, '/opportunities', 'POST', {
      customer_id: customer.id, title: '体验环境 · 试点实施成交', amount: '125000',
    }, 201);
    for (const stage of ['solution', 'negotiation', 'won']) {
      deal = await request(sales, '/opportunities/' + deal.id + '/stage', 'PATCH', { version: deal.version, stage });
    }
    if (phase46) await salesWorkspace(sales, manager, customer, visit, task, current);

    await screenshot(manager, '/management', (page) => page.getByText('¥125,000.00', { exact: true }), '02-dashboard');
    await manager.goto(base + '/management/team');
    const deck = manager.locator('.member-deck-stack');
    await deck.waitFor();
    const initial = await deck.locator('.member-card-content h3').innerText();
    await deck.focus();
    await deck.press('ArrowRight');
    await manager.waitForFunction((name) => document.querySelector('.member-card-content h3')?.textContent !== name, initial);
    const box = await deck.boundingBox();
    await manager.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await manager.mouse.down();
    await manager.mouse.move(box.x + box.width / 2 + 135, box.y + box.height / 2, { steps: 8 });
    await manager.mouse.up();
    await deck.getByRole('heading', { name: initial }).waitFor();
    await deck.locator('.member-card-flight').waitFor({ state: 'hidden' });
    await deck.evaluate((node) => node.blur());
    await manager.screenshot({ path: path.join(output, '03-team.png'), animations: 'disabled' });
    await screenshot(manager, '/management/activities', (page) => page.getByText(/最后同步 \d{4}年/), '04-activities');
    await screenshot(manager, '/customers', (page) => page.getByText('华星科技', { exact: true }), '05-customers');
    await screenshot(manager, '/management/pipeline', (page) => page.getByText('方案沟通', { exact: true }), '06-pipeline');
    await screenshot(manager, '/workbench', (page) => page.getByText('团队经营分析待接入', { exact: false }), '07-assistant');
    assert.deepEqual(errors, []);
    console.log('Phase 4.5 browser workflow, polling, reload, swipe controls and screenshots passed.');
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
