#!/usr/bin/env node
/**
 * 真实浏览器（Playwright + Chromium）端到端 UI 验收：
 * 经 Vite dev server（/api 代理到后端）打开「材料进场」「余料退场」两个页面，
 * 用页面上的 data-testid 控件走完任务剧本。所有业务动作都等待对应的 /actions
 * HTTP 响应后再断言，避免提示条残留造成的时序竞争；弹窗类动作在点击弹窗提交时等响应。
 *
 * 用法： node ui_playwright.mjs [frontend_url] [api_base]
 * 默认 http://127.0.0.1:5174 与 http://127.0.0.1:8013
 * 本地 Chromium 缺系统库时用 LD_LIBRARY_PATH 指向 verify/chrome-libs/root 下的库目录。
 */
import { chromium } from '/workspace/verify/ui-smoke/node_modules/playwright/index.mjs'
import { mkdirSync, readdirSync, existsSync } from 'node:fs'

const FRONT = process.argv[2] || 'http://127.0.0.1:5174'
const API = process.argv[3] || 'http://127.0.0.1:8013'
const MATERIAL = '浏览器验收袋装材料（同批 B-PW）'
const BATCH = 'B-PW'
const SHOT_DIR = '/workspace/verify/screenshots'
mkdirSync(SHOT_DIR, { recursive: true })

const failures = []
let passed = 0
function check(name, cond, detail = '') {
  passed += 1
  const detailText = typeof detail === 'object' ? JSON.stringify(detail) : String(detail)
  console.log(`[${cond ? 'PASS' : 'FAIL'}] ${name}${detailText ? ` —— ${detailText}` : ''}`)
  if (!cond) failures.push(`${name}: ${detailText}`)
}

async function api(method, path, payload) {
  const res = await fetch(API + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: payload ? JSON.stringify(payload) : undefined,
  })
  return res.json()
}

function findChromium() {
  if (process.env.PW_CHROME) return process.env.PW_CHROME
  const root = `${process.env.HOME || '/home/node'}/.cache/ms-playwright`
  if (!existsSync(root)) return undefined
  const dir = readdirSync(root)
    .filter((name) => name.startsWith('chromium-') && !name.includes('headless'))
    .sort()
    .pop()
  const candidate = dir ? `${root}/${dir}/chrome-linux/chrome` : undefined
  return candidate && existsSync(candidate) ? candidate : undefined
}

const browser = await chromium.launch({
  headless: true,
  executablePath: findChromium(),
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
})
console.log('使用 Chromium:', findChromium() || 'Playwright 默认（headless shell）')
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } })
const consoleErrors = []
const http404 = []
page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()) })
page.on('pageerror', (err) => consoleErrors.push('pageerror: ' + err.message))
page.on('response', (res) => { if (res.status() === 404) http404.push(res.url()) })

async function gotoModule(key) {
  await page.goto(`${FRONT}/${key}`, { waitUntil: 'networkidle' })
  await page.getByTestId('batch-ledger-panel').waitFor({ timeout: 15000 })
}
async function openCreateAndFill(fields) {
  await page.getByTestId('open-create').click()
  await page.getByTestId('create-modal').waitFor()
  for (const [k, v] of Object.entries(fields)) {
    await page.getByTestId(`create-${k}`).fill(String(v))
  }
  await page.getByTestId('submit-create').click()
  await page.getByTestId('create-modal').waitFor({ state: 'detached' })
  // 登记后列表与台账会刷新
  await page.waitForTimeout(200)
}
async function findRowIdByCode(module, code) {
  const data = await api('GET', `/api/${module}?size=200`)
  const row = data.items.find((r) => r['登记编号'] === code)
  if (!row) throw new Error(`找不到登记编号 ${code} 的 ${module} 记录`)
  return row.id
}
/** 点击行内直接动作按钮并等待该动作的 HTTP 响应，返回 ActionResult JSON。 */
async function runRowAction(module, id, action) {
  const urlPattern = new RegExp(`/api/${module}/${id}/actions$`)
  const [resp] = await Promise.all([
    page.waitForResponse(
      (r) => urlPattern.test(new URL(r.url()).pathname) && r.request().method() === 'POST',
      { timeout: 15000 },
    ),
    page.getByTestId(`action-${id}-${action}`).click(),
  ])
  return resp.json()
}
/** 打开带表单的动作弹窗。 */
async function openActionDialog(id, action) {
  await page.getByTestId(`action-${id}-${action}`).click()
  await page.getByTestId('action-modal').waitFor()
}
/** 向已打开的动作弹窗填值、提交，并等待动作响应。 */
async function submitOpenDialog(id, fields) {
  for (const [k, v] of Object.entries(fields)) {
    await page.getByTestId(`action-field-${k}`).fill(String(v))
  }
  const urlPattern = new RegExp(`/api/material_out/${id}/actions$`)
  const [resp] = await Promise.all([
    page.waitForResponse(
      (r) => urlPattern.test(new URL(r.url()).pathname) && r.request().method() === 'POST',
      { timeout: 15000 },
    ),
    page.getByTestId('action-submit').click(),
  ])
  await page.getByTestId('action-modal').waitFor({ state: 'detached' })
  await page.waitForTimeout(150)
  return resp.json()
}
/** 打开带表单的动作弹窗，填写后提交，并等待动作响应。 */
async function submitDialogAction(id, action, fields) {
  await openActionDialog(id, action)
  return submitOpenDialog(id, fields)
}
async function dialogDefault(field) {
  return page.getByTestId(`action-field-${field}`).inputValue()
}
async function waitFooterError(text, timeout = 10000) {
  await page.waitForFunction(
    (t) => document.querySelector('.page-foot .error-text')?.textContent?.includes(t) ?? false,
    text, { timeout },
  )
  return (await page.locator('.page-foot .error-text').textContent())?.trim() || ''
}
async function waitNotice(text, timeout = 10000) {
  await page.waitForFunction(
    (t) => document.querySelector('[data-testid="action-notice"]')?.textContent?.includes(t) ?? false,
    text, { timeout },
  )
  return (await page.getByTestId('action-notice').textContent())?.trim() || ''
}
async function ledgerDomNumbers() {
  const get = async (testid) => Number((await page.getByTestId(testid).textContent())?.trim())
  return {
    in: await get(`ledger-confirmed-in-${MATERIAL}`),
    out: await get(`ledger-real-out-${MATERIAL}`),
    occ: await get(`ledger-reservation-${MATERIAL}`),
  }
}
async function waitLedgerDom(expected) {
  await page.waitForFunction(
    ([m, exp]) => {
      const q = (t) => Number(document.querySelector(`[data-testid="${t}-${CSS.escape(m)}"]`)?.textContent)
      return q('ledger-confirmed-in') === exp.in && q('ledger-real-out') === exp.out && q('ledger-reservation') === exp.occ
    },
    [MATERIAL, expected], { timeout: 12000 },
  )
  return ledgerDomNumbers()
}

try {
  // ---------- 1) 材料进场页：登记 10 袋并确认 ----------
  console.log('\n── 浏览器步骤 1：材料进场 10 袋并确认 ──')
  await gotoModule('material_in')
  await openCreateAndFill({
    材料名称: MATERIAL, 规格型号: `批次 ${BATCH} / 袋装`, 进场数量: 10,
    供应商: '浏览器供应商', 登记编号: 'MATE-PW-10', 负责人: '材料员周', 附注: '只到货 10 袋',
  })
  const in10Id = await findRowIdByCode('material_in', 'MATE-PW-10')
  const cIn10 = await runRowAction('material_in', in10Id, '确认进场')
  check('进场页 UI 确认 10 袋（响应 ok）', cIn10.ok === true, cIn10.message)
  await waitNotice('材料进场已确认进场')
  await page.screenshot({ path: `${SHOT_DIR}/01-material-in-10.png`, fullPage: true })

  // ---------- 2) 余料退场页：7 与 6 两笔登记 + 提交确认拿回执 ----------
  console.log('\n── 浏览器步骤 2：两笔退场 7 / 6，提交确认拿回执 ──')
  await gotoModule('material_out')
  await openCreateAndFill({
    材料名称: MATERIAL, 退场数量: 7, 退场原因: '同批余料退场-前车',
    退场日期: '2026-12-02', 登记编号: 'OUT-PW-07', 负责人: '材料员吴', 附注: '第一笔 7 袋', 批次: BATCH,
  })
  const r1 = await findRowIdByCode('material_out', 'OUT-PW-07')
  await openCreateAndFill({
    材料名称: MATERIAL, 退场数量: 6, 退场原因: '同批余料退场-后车',
    退场日期: '2026-12-02', 登记编号: 'OUT-PW-06', 负责人: '材料员郑', 附注: '第二笔 6 袋', 批次: BATCH,
  })
  const r2 = await findRowIdByCode('material_out', 'OUT-PW-06')

  const s1 = await runRowAction('material_out', r1, '提交确认')
  const no1 = s1.entry?.回执编号 || ''
  check('第一笔提交确认成功并返回回执号', s1.ok === true && /^ZC-\d{8}-\d{4}$/.test(no1), s1.message)
  await waitNotice(no1)
  const s2 = await runRowAction('material_out', r2, '提交确认')
  const no2 = s2.entry?.回执编号 || ''
  check('第二笔提交确认成功并返回不同回执号', s2.ok === true && /^ZC-\d{8}-\d{4}$/.test(no2) && no1 !== no2,
    { no1, no2 })
  await waitNotice(no2)

  let nums = await waitLedgerDom({ in: 10, out: 0, occ: 13 })
  check('退场页面板开场 入10 / 退0 / 占13', nums.in === 10 && nums.out === 0 && nums.occ === 13, nums)
  await page.screenshot({ path: `${SHOT_DIR}/02-two-receipts.png`, fullPage: true })

  // ---------- 3) 前车实装 5，暂扣 ----------
  console.log('\n── 浏览器步骤 3：前车实装 5 袋并暂扣装车结果 ──')
  await openActionDialog(r1, '实装装车')
  const qtyDefault = await dialogDefault('数量')
  check('实装弹窗数量默认剩余 7', qtyDefault === '7', `默认=${qtyDefault}`)
  const load5 = await submitOpenDialog(r1, {
    数量: 5, 车号: '前车·豫PW0007', 司机: '', 备注: '装车点先实际办完该载货',
  })
  check('UI 实装 5 响应成功且口径正确',
    load5.ok === true && load5.entry.实装数量 === 5 && load5.entry.装车签字状态 === '待签字'
      && load5.entry.占量余额 === 2 && load5.entry.待装留存 === 2,
    load5.message)
  await waitNotice('已实装 5')
  await page.screenshot({ path: `${SHOT_DIR}/03-front-load-5-held.png`, fullPage: true })

  // ---------- 4) 材料进场页补入 1 袋并确认 ----------
  console.log('\n── 浏览器步骤 4：材料进场列表确认补入 1 袋 ──')
  await gotoModule('material_in')
  await openCreateAndFill({
    材料名称: MATERIAL, 规格型号: `批次 ${BATCH} / 袋装补入`, 进场数量: 1,
    供应商: '浏览器供应商', 登记编号: 'MATE-PW-ADD1', 负责人: '材料员周', 附注: '补入 1 袋',
  })
  const add1Id = await findRowIdByCode('material_in', 'MATE-PW-ADD1')
  const cAdd1 = await runRowAction('material_in', add1Id, '确认进场')
  check('补入 1 袋确认进场响应成功', cAdd1.ok === true, cAdd1.message)
  await waitLedgerDom({ in: 11, out: 5, occ: 8 })
  check('补入确认后材料进场页台账确认入量=11（此时真退 5、占 8）', true)
  await page.screenshot({ path: `${SHOT_DIR}/04-material-in-add1.png`, fullPage: true })

  // ---------- 5) 回退场页：撤余量 + 后车继续（未清点被拦） ----------
  console.log('\n── 浏览器步骤 5：撤余量与后车继续原号；未清点被拦 ──')
  await gotoModule('material_out')
  await openActionDialog(r1, '撤余量')
  check('撤余量弹窗默认 2', await dialogDefault('数量') === '2', await dialogDefault('数量'))
  const cancel = await submitOpenDialog(r1, {
    数量: 2, 申请人: '库管', 原因: '库管送出撤销该笔未装余量请求',
  })
  check('撤余量请求成功且仍待清点/占量未释放',
    cancel.ok === true && cancel.entry.撤销请求.状态 === '待清点' && cancel.entry.占量余额 === 2,
    cancel.message)

  const blocked = await runRowAction('material_out', r2, '继续原号')
  check('未清点时后车 6 袋被动作接口拒绝（可办 4、前车占住 2）',
    blocked.ok === false && blocked.message.includes('可办量只有 4') && blocked.message.includes('待装区'),
    blocked.message)
  const footer = await waitFooterError('可办量只有 4')
  check('页面页脚同步展示拦截原因', footer.includes('待装区') && footer.includes(no1), footer.slice(0, 160))
  const r2Blocked = await api('GET', `/api/material_out/${r2}`)
  check('被拦后 R2 仍原号 6、无装车记录',
    r2Blocked.回执编号 === no2 && r2Blocked.退场数量 === 6 && r2Blocked.实装数量 === 0,
    { 回执: r2Blocked.回执编号, 实装: r2Blocked.实装数量 })
  await page.screenshot({ path: `${SHOT_DIR}/05-rear-blocked.png`, fullPage: true })

  // ---------- 6) 清点签退 2 + 司机签字 ----------
  console.log('\n── 浏览器步骤 6：仓管清点签退 2 袋；收到装车签字 ──')
  await openActionDialog(r1, '清点签退')
  check('清点签退弹窗默认 2', await dialogDefault('数量') === '2', await dialogDefault('数量'))
  const signoff = await submitOpenDialog(r1, {
    数量: 2, 仓管: '仓管清点员老李', 备注: '待装区两袋清点无误并签退',
  })
  check('清点签退成功：释出 2、占量清零、撤销请求已签退释出、回执办结',
    signoff.ok === true && signoff.entry.签退释出数量 === 2 && signoff.entry.占量余额 === 0
      && signoff.entry.撤销请求.状态 === '已签退释出' && signoff.entry.status === '已确认',
    signoff.message)

  const driverSign = await submitDialogAction(r1, '装车签字', { 签字人: '前车司机王师傅' })
  check('司机装车签字登记成功（5 袋、数量不变）',
    driverSign.ok === true && driverSign.entry.装车签字状态 === '已签字' && driverSign.entry.实装数量 === 5,
    driverSign.message)

  // ---------- 7) 后车原号继续 6；终态核对 ----------
  console.log('\n── 浏览器步骤 7：后车按原号继续 6 袋并核对总退量 11 ──')
  const cont = await runRowAction('material_out', r2, '继续原号')
  check('后车按原回执号办完 6 袋（响应 entry 校验）',
    cont.ok === true && cont.entry.回执编号 === no2 && cont.entry.退场数量 === 6
      && cont.entry.实装数量 === 6 && cont.entry.占量余额 === 0,
    cont.message)
  await waitNotice(no2)
  const finalNums = await waitLedgerDom({ in: 11, out: 11, occ: 0 })
  check('退场页面板终态 入11/退11/占0',
    finalNums.in === 11 && finalNums.out === 11 && finalNums.occ === 0, finalNums)
  const led = await api('GET', `/api/ledger/batches?material=${encodeURIComponent(MATERIAL)}`)
  const batch = led.batches[0]
  check('台账：无新占量，仍只有两张原回执且号不变；释出 2 不重复计退',
    batch.receipts.length === 2
      && batch.receipts.map((r) => r.回执编号).sort().join() === [no1, no2].sort().join()
      && batch.确认入量 === 11 && batch.真实退量 === 11 && batch.仍有效占量 === 0
      && batch.清点签退释出 === 2,
    { nos: batch.receipts.map((r) => r.回执编号), out: batch.真实退量, released: batch.清点签退释出 })
  await page.screenshot({ path: `${SHOT_DIR}/06-final-ledger-material-out.png`, fullPage: true })

  // ---------- 8) 分别恢复两张原回执 ----------
  console.log('\n── 浏览器步骤 8：分别恢复两张原回执 ──')
  const rest1 = await runRowAction('material_out', r1, '恢复回执')
  check('恢复第一笔原回执（7 原数，认实装5+释出2，原号不变）',
    rest1.ok === true && rest1.entry.回执编号 === no1 && rest1.entry.退场数量 === 7
      && rest1.entry.实装数量 === 5 && rest1.entry.签退释出数量 === 2,
    rest1.message)
  const rest2 = await runRowAction('material_out', r2, '恢复回执')
  check('恢复第二笔原回执（6 原数，认实装6，原号不变）',
    rest2.ok === true && rest2.entry.回执编号 === no2 && rest2.entry.退场数量 === 6
      && rest2.entry.实装数量 === 6 && rest2.entry.占量余额 === 0,
    rest2.message)

  // ---------- 9) 材料进场页同批核对 ----------
  console.log('\n── 浏览器步骤 9：材料进场页显示同一批实装与退回 ──')
  await gotoModule('material_in')
  const inPageNums = await waitLedgerDom({ in: 11, out: 11, occ: 0 })
  check('材料进场页面板与退场页同一口径：入11/退11/占0',
    inPageNums.in === 11 && inPageNums.out === 11 && inPageNums.occ === 0, inPageNums)
  await page.screenshot({ path: `${SHOT_DIR}/07-material-in-final-reconcile.png`, fullPage: true })

  const badConsole = consoleErrors.filter((t) => !t.includes('Download the Vue Devtools') && !t.includes('v-scx'))
  const bad404 = http404.filter((u) => !u.includes('favicon'))
  check('浏览器控制台无未捕获错误', badConsole.length === 0, badConsole.slice(0, 3).join(' | '))
  check('页面资源与接口无 404（favicon 除外）', bad404.length === 0, bad404.join(' | '))
} catch (err) {
  check('UI 剧本执行未抛异常', false, String(err && err.stack || err))
  try { await page.screenshot({ path: `${SHOT_DIR}/99-error.png`, fullPage: true }) } catch {}
} finally {
  await browser.close()
}

console.log('\n' + '=' * 72)
console.log(`Playwright UI 检查 ${passed} 项，失败 ${failures.length} 项；截图在 ${SHOT_DIR}`)
if (failures.length) {
  for (const f of failures) console.log('  -', f)
  process.exit(1)
}
console.log('UI PLAYWRIGHT PASS：两个页面真实浏览器驱动全剧本通过。')
process.exit(0)
