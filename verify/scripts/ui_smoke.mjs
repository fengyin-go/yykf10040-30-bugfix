#!/usr/bin/env node
/**
 * UI 冒烟：用 jsdom 挂载真实的 Vue 工作台组件（经 Vite ssrLoadModule 编译 SFC），
 * 通过页面上的 data-testid 按钮 / 弹窗驱动完整冲突剧本，验证前端接线与台账面板。
 *
 * 前置：后端在 BASE 运行（默认 http://127.0.0.1:8013，使用全新空库）。
 * 用法： node ui_smoke.mjs [base_url]
 */
import { createRequire } from 'node:module'
import { JSDOM } from '/workspace/verify/ui-smoke/node_modules/jsdom/lib/api.js'

const BASE = process.argv[2] || 'http://127.0.0.1:8013'
const FRONTEND_ROOT = '/workspace/frontend'
const MATERIAL = 'UI冒烟袋装材料（同批 B-UI）'
const BATCH = 'B-UI'

const dom = new JSDOM('<!doctype html><html><body><div id="app"></div></body></html>', {
  url: 'http://localhost/',
  pretendToBeVisual: true,
})
globalThis.window = dom.window
globalThis.document = dom.window.document
Object.defineProperty(globalThis, 'navigator', {
  value: dom.window.navigator, configurable: true, writable: true,
})
globalThis.HTMLElement = dom.window.HTMLElement
globalThis.HTMLInputElement = dom.window.HTMLInputElement
globalThis.HTMLTextAreaElement = dom.window.HTMLTextAreaElement
globalThis.SVGElement = dom.window.SVGElement
globalThis.Element = dom.window.Element
globalThis.DocumentFragment = dom.window.DocumentFragment
globalThis.Document = dom.window.Document
globalThis.Text = dom.window.Text
globalThis.Comment = dom.window.Comment
globalThis.Attr = dom.window.Attr
globalThis.DOMTokenList = dom.window.DOMTokenList
globalThis.NodeList = dom.window.NodeList
globalThis.HTMLCollection = dom.window.HTMLCollection
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window)
globalThis.MouseEvent = dom.window.MouseEvent
globalThis.Event = dom.window.Event
globalThis.Node = dom.window.Node
if (!globalThis.requestAnimationFrame) {
  globalThis.requestAnimationFrame = (cb) => setTimeout(() => cb(Date.now()), 0)
  globalThis.cancelAnimationFrame = (id) => clearTimeout(id)
}
dom.window.requestAnimationFrame = globalThis.requestAnimationFrame
dom.window.cancelAnimationFrame = globalThis.cancelAnimationFrame

const nodeFetch = globalThis.fetch.bind(globalThis)
globalThis.fetch = (input, init) => {
  const url = typeof input === 'string' && input.startsWith('/') ? BASE + input : input
  return nodeFetch(url, init)
}

const require = createRequire(import.meta.url)
const { createApp } = require('/workspace/frontend/node_modules/vue')

const failures = []
function check(name, cond, detail = '') {
  console.log(`[${cond ? 'PASS' : 'FAIL'}] ${name}${detail ? ` —— ${detail}` : ''}`)
  if (!cond) failures.push(`${name}: ${detail}`)
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
async function waitFor(pred, label, timeout = 12000) {
  const start = Date.now()
  let lastErr
  while (Date.now() - start < timeout) {
    try {
      const v = await pred()
      if (v) return v
    } catch (err) {
      lastErr = err
    }
    await sleep(80)
  }
  throw new Error(`等待超时：${label} ${lastErr ? String(lastErr) : ''}`)
}
const $ = (sel, root = document) => root.querySelector(sel)
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)]

function setValue(el, value) {
  const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(proto, 'value').set
  setter.call(el, String(value))
  el.dispatchEvent(new window.Event('input', { bubbles: true }))
  el.dispatchEvent(new window.Event('change', { bubbles: true }))
}
function clickEl(el) {
  el.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true, view: window }))
}
async function clickTestid(testid) {
  const el = await waitFor(() => $(`[data-testid="${testid}"]`), `按钮 ${testid}`)
  clickEl(el)
  return el
}
async function api(method, path, payload) {
  const res = await fetch(BASE + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: payload ? JSON.stringify(payload) : undefined,
  })
  return res.json()
}
async function action(id, act, values = {}) {
  return api('POST', `/api/material_out/${id}/actions`, { action: act, values })
}
async function ledgerOne() {
  const data = await api('GET', `/api/ledger/batches?material=${encodeURIComponent(MATERIAL)}`)
  return data.batches[0]
}

let app = null
let host = null
async function mountPage(moduleKey) {
  unmountPage()
  const vite = await import('/workspace/frontend/node_modules/vite/dist/node/index.js')
  const server = await vite.createServer({
    root: FRONTEND_ROOT,
    configFile: `${FRONTEND_ROOT}/vite.config.ts`,
    server: { middlewareMode: true },
    logLevel: 'error',
  })
  const Component = await server.ssrLoadModule('/src/views/WorkbenchView.vue')
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(Component.default || Component, { moduleKey })
  app.mount(host)
  return server
}
function unmountPage() {
  try { app?.unmount() } catch {}
  host?.remove()
  app = null
  host = null
}

async function submitActionDialog(expectedTestid = 'action-submit') {
  await clickTestid(expectedTestid)
  await waitFor(() => !$('[data-testid="action-modal"]'), '动作弹窗关闭')
  await sleep(150)
}
async function noticeText() {
  const el = await waitFor(() => $('[data-testid="action-notice"]'), '成功提示条')
  return el.textContent.trim()
}
async function footerError() {
  await sleep(200)
  return $('.page-foot .error-text')?.textContent?.trim() || ''
}

async function main() {
  // ---- 种子：进场 10 袋并确认；7 / 6 两笔提交确认拿回执 ----
  const in10 = await api('POST', '/api/material_in', { values: {
    材料名称: MATERIAL, 规格型号: `批次 ${BATCH} / 袋装`, 进场数量: 10,
    登记编号: 'MATE-UI-10', 负责人: '材料员周',
  } })
  await api('POST', `/api/material_in/${in10.entry.id}/actions`, { action: '确认进场' })
  const o7 = await api('POST', '/api/material_out', { values: {
    材料名称: MATERIAL, 批次: BATCH, 退场数量: 7, 退场原因: 'UI前车',
    登记编号: 'OUT-UI-07', 负责人: '材料员吴',
  } })
  const o6 = await api('POST', '/api/material_out', { values: {
    材料名称: MATERIAL, 批次: BATCH, 退场数量: 6, 退场原因: 'UI后车',
    登记编号: 'OUT-UI-06', 负责人: '材料员郑',
  } })
  const r1 = o7.entry.id
  const r2 = o6.entry.id
  const s1 = await action(r1, '提交确认')
  const s2 = await action(r2, '提交确认')
  const no1 = s1.entry.回执编号
  const no2 = s2.entry.回执编号
  check('种子：两张回执开出', !!no1 && !!no2 && no1 !== no2, `${no1} / ${no2}`)

  // ---- 挂载余料退场页 ----
  const server1 = await mountPage('material_out')
  await waitFor(() => $('[data-testid="batch-ledger-panel"] .batch-card'), '台账面板批次卡片')
  await waitFor(() => document.body.textContent.includes(no1), '表格出现第一笔回执号')
  check('页面渲染台账面板与两张回执', document.body.textContent.includes(MATERIAL)
    && document.body.textContent.includes(no2))
  let led = await ledgerOne()
  check('面板数据（API）开场 入10/占13', led.确认入量 === 10 && led.仍有效占量 === 13,
    { in: led.确认入量, occ: led.仍有效占量 })

  // ---- UI：第一笔实装 5（弹窗填数量/车号） ----
  await clickTestid(`action-${r1}-实装装车`)
  await waitFor(() => $('[data-testid="action-modal"]'), '实装弹窗')
  const qtyInput = $('[data-testid="action-field-数量"]')
  check('实装弹窗数量默认带出剩余 7', qtyInput.value === '7', `默认值=${qtyInput.value}`)
  setValue(qtyInput, 5)
  setValue($('[data-testid="action-field-车号"]'), 'UI前车·A0007')
  await submitActionDialog()
  const n1 = await noticeText()
  check('UI 实装 5 成功提示含回执与真实退量口径', n1.includes('已实装 5') && n1.includes(no1), n1.slice(0, 80))
  const r1AfterLoad = await api('GET', `/api/material_out/${r1}`)
  check('UI 操作落库：R1 实装 5、待签字、余额 2',
    r1AfterLoad.entry.实装数量 === 5 && r1AfterLoad.entry.装车签字状态 === '待签字'
    && r1AfterLoad.entry.占量余额 === 2 && r1AfterLoad.entry.待装留存 === 2,
    { 实装: r1AfterLoad.entry.实装数量, 余额: r1AfterLoad.entry.占量余额 })
  await server1.close()
  unmountPage()

  // ---- 挂载材料进场页：用登记弹窗补入 1 袋并确认 ----
  const server2 = await mountPage('material_in')
  await waitFor(() => $('[data-testid="open-create"]'), '材料进场页')
  await clickTestid('open-create')
  await waitFor(() => $('[data-testid="create-modal"]'), '进场登记弹窗')
  setValue($('[data-testid="create-材料名称"]'), MATERIAL)
  setValue($('[data-testid="create-规格型号"]'), `批次 ${BATCH} / 袋装补入`)
  setValue($('[data-testid="create-进场数量"]'), 1)
  setValue($('[data-testid="create-供应商"]'), 'UI供应商')
  setValue($('[data-testid="create-登记编号"]'), 'MATE-UI-ADD1')
  setValue($('[data-testid="create-负责人"]'), '材料员周')
  setValue($('[data-testid="create-附注"]'), '补入 1 袋')
  await clickTestid('submit-create')
  await waitFor(() => !$('[data-testid="create-modal"]'), '登记弹窗关闭')
  await sleep(200)
  const inRows = await api('GET', '/api/material_in?size=200')
  const addRow = inRows.items.find((r) => r['登记编号'] === 'MATE-UI-ADD1')
  check('UI 登记补入 1 袋已落库', !!addRow && Number(addRow['进场数量']) === 1, addRow?.id)
  await clickTestid(`action-${addRow.id}-确认进场`)
  const nIn = await noticeText()
  check('材料进场页 UI 确认补入成功', nIn.includes('确认进场'), nIn.slice(0, 60))
  await waitFor(async () => (await ledgerOne()).确认入量 === 11, '台账入量 11')
  led = await ledgerOne()
  check('补入后同批确认入量 11', led.确认入量 === 11, led.确认入量)
  await server2.close()
  unmountPage()

  // ---- 重新挂载余料退场页，走冲突后半段（全部点页面按钮） ----
  const server3 = await mountPage('material_out')
  await waitFor(() => $(`[data-testid="ledger-receipt-${r1}"]`), 'R1 台账明细行')

  // 撤余量弹窗（默认数量 2）
  await clickTestid(`action-${r1}-撤余量`)
  await waitFor(() => $('[data-testid="action-modal"]'), '撤余量弹窗')
  check('撤余量弹窗默认带出剩余 2', $('[data-testid="action-field-数量"]').value === '2',
    $('[data-testid="action-field-数量"]').value)
  await submitActionDialog()
  const nCancel = await noticeText()
  check('UI 撤余量请求已送出（待清点）', nCancel.includes('撤销请求') && nCancel.includes('待清点'), nCancel.slice(0, 80))

  // 后车继续原号：未清点应被页面拦截，错误进页脚
  await clickTestid(`action-${r2}-继续原号`)
  await waitFor(() => {
    const t = $('.page-foot .error-text')?.textContent?.trim() || ''
    return t.includes('可办量只有 4')
  }, '后车被拦截错误')
  const errBlock = $('.page-foot .error-text').textContent.trim()
  check('UI 后车继续被拦截且提示可办 4 / 前车占住', errBlock.includes('4') && errBlock.includes('待装区'),
    errBlock.slice(0, 120))

  // 仓管清点签退 2（弹窗默认 2）
  await clickTestid(`action-${r1}-清点签退`)
  await waitFor(() => $('[data-testid="action-modal"]'), '清点签退弹窗')
  check('清点签退弹窗默认带出待装 2', $('[data-testid="action-field-数量"]').value === '2',
    $('[data-testid="action-field-数量"]').value)
  setValue($('[data-testid="action-field-仓管"]'), 'UI仓管老李')
  await submitActionDialog()
  const nSign = await noticeText()
  check('UI 清点签退 2 成功并释出', nSign.includes('清点并签退') && nSign.includes('释出'), nSign.slice(0, 100))

  // 司机装车签字弹窗
  await clickTestid(`action-${r1}-装车签字`)
  await waitFor(() => $('[data-testid="action-modal"]'), '装车签字弹窗')
  setValue($('[data-testid="action-field-签字人"]'), 'UI司机王')
  await submitActionDialog()
  const nDriver = await noticeText()
  check('UI 登记司机装车签字成功', nDriver.includes('装车签字') && nDriver.includes('5'), nDriver.slice(0, 100))

  // 后车再次按原号继续 6 → 成功
  await clickTestid(`action-${r2}-继续原号`)
  await waitFor(() => {
    const el = $('[data-testid="action-notice"]')
    return el && el.textContent.includes('已实装 6')
  }, '后车 6 袋成功提示')
  const nCont = $('[data-testid="action-notice"]').textContent.trim()
  check('UI 后车按原号办完 6 袋（回执号不变）', nCont.includes(no2), nCont.slice(0, 100))

  // 台账面板 DOM 数字
  await waitFor(() => {
    const el = $(`[data-testid="ledger-real-out-${MATERIAL}"]`)
    return el && el.textContent.trim() === '11'
  }, '面板真实退量 11')
  const domReal = $(`[data-testid="ledger-real-out-${MATERIAL}"]`).textContent.trim()
  const domOcc = $(`[data-testid="ledger-reservation-${MATERIAL}"]`).textContent.trim()
  check('余料退场页面板显示 真实退量=11 / 仍有效占量=0', domReal === '11' && domOcc === '0',
    { domReal, domOcc })
  led = await ledgerOne()
  check('API 终态 入11/退11/占0，仍只有两张回执',
    led.确认入量 === 11 && led.真实退量 === 11 && led.仍有效占量 === 0 && led.receipts.length === 2
    && led.receipts.map((r) => r.回执编号).sort().join() === [no1, no2].sort().join(),
    { in: led.确认入量, out: led.真实退量, occ: led.仍有效占量, nos: led.receipts.map((r) => r.回执编号) })

  // 恢复两张原回执（直接按钮）
  await clickTestid(`action-${r1}-恢复回执`)
  await waitFor(() => $('[data-testid="action-notice"]')?.textContent.includes('恢复'), '恢复 R1 提示')
  const nRest1 = $('[data-testid="action-notice"]').textContent.trim()
  check('UI 恢复第一笔原回执', nRest1.includes(no1) && nRest1.includes('实装') , nRest1.slice(0, 100))
  await clickTestid(`action-${r2}-恢复回执`)
  await waitFor(() => $('[data-testid="action-notice"]')?.textContent.includes(no2), '恢复 R2 提示')
  check('UI 恢复第二笔原回执', $('[data-testid="action-notice"]').textContent.includes(no2))

  await server3.close()
  unmountPage()

  // ---- 两处页面同一批核对：再挂材料进场页看同一台账 ----
  const server4 = await mountPage('material_in')
  await waitFor(() => $(`[data-testid="ledger-confirmed-in-${MATERIAL}"]`)?.textContent?.trim() === '11',
    '材料进场页确认入量 11')
  const inDom = $(`[data-testid="ledger-confirmed-in-${MATERIAL}"]`).textContent.trim()
  const outDom2 = $(`[data-testid="ledger-real-out-${MATERIAL}"]`).textContent.trim()
  const occDom2 = $(`[data-testid="ledger-reservation-${MATERIAL}"]`).textContent.trim()
  check('材料进场页台账与退场页一致：入11/退11/占0', inDom === '11' && outDom2 === '11' && occDom2 === '0',
    { inDom, outDom2, occDom2 })
  await server4.close()
  unmountPage()

  console.log('\n' + '=' * 64)
  if (failures.length) {
    console.log(`UI SMOKE FAIL：${failures.length} 项`)
    for (const f of failures) console.log('  -', f)
    process.exit(1)
  }
  console.log('UI SMOKE PASS：真实组件页面驱动完整剧本，两处页面台账一致。')
  process.exit(0)
}

main().catch((err) => {
  console.error('UI SMOKE ERROR:', err)
  try {
    console.error(document.body.innerHTML.slice(0, 2000))
  } catch {}
  process.exit(2)
})
