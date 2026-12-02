<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <p v-if="noticeMessage" class="notice-text" data-testid="action-notice" role="status">
      {{ noticeMessage }}
    </p>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <BatchLedgerPanel v-if="showLedger" :tick="ledgerTick" />

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th v-for="column in extraColumns" :key="`extra-${column}`">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td v-for="column in extraColumns" :key="`extra-cell-${column}`"
            :class="{ 'receipt-cell': column === '回执编号' }">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="clickAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + extraColumns.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <label v-if="meta.key === 'material_out'" class="create-field">
          <span>批次（可选，用于同批核对）</span>
          <input v-model="createValues['批次']" data-testid="create-批次" placeholder="如 B-20261202；留空则按材料名称归批" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="actionDialog" class="modal-backdrop" data-testid="action-modal" @click.self="closeActionDialog">
      <form class="modal" @submit.prevent="submitActionDialog">
        <h3>{{ actionDialog.spec.title || actionDialog.action }}</h3>
        <p class="action-modal-context">
          回执：{{ String(actionDialog.row['回执编号'] || '尚未开出') }}　·　原申请
          {{ String(actionDialog.row['退场数量'] ?? '—') }} 袋　·　当前阶段：{{ String(actionDialog.row['占量阶段'] || actionDialog.row.status) }}
        </p>
        <label v-for="field in actionDialog.spec.fields" :key="field.key" class="create-field">
          <span>{{ field.label }}</span>
          <textarea
            v-if="field.type === 'textarea'"
            v-model="actionDialog.values[field.key]"
            :data-testid="`action-field-${field.key}`"
            :placeholder="field.placeholder"
            rows="2"
            :required="field.required === true"
          />
          <input
            v-else
            v-model="actionDialog.values[field.key]"
            :data-testid="`action-field-${field.key}`"
            :type="field.type === 'number' ? 'number' : 'text'"
            :min="field.type === 'number' ? 1 : undefined"
            :placeholder="field.placeholder"
            :required="field.required === true"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeActionDialog">取消</button>
          <button class="btn primary" data-testid="action-submit" type="submit">
            确认{{ actionDialog.action }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import BatchLedgerPanel from '@/components/BatchLedgerPanel.vue'
import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ActionFormSpec, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const extraColumns: string[] = meta.extraColumns ?? []
const showLedger = computed(() => meta.key === 'material_out' || meta.key === 'material_in')
const ledgerTick = ref(0)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const actionDialog = ref<{
  action: string
  row: EntryRow
  spec: ActionFormSpec
  values: Record<string, string>
} | null>(null)
let noticeTimer: number | undefined

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function showNotice(message: string) {
  noticeMessage.value = message
  if (noticeTimer) window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => {
    noticeMessage.value = ''
  }, 12000)
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    showNotice(result.message)
    await reload()
    ledgerTick.value += 1
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function remainingOf(row: EntryRow): number {
  return Number(row['退场数量'] ?? 0) - Number(row['实装数量'] ?? 0) - Number(row['签退释出数量'] ?? 0)
}

function stagedOf(row: EntryRow): number {
  const staged = Number(row['待装留存'] ?? 0)
  return Number.isFinite(staged) && staged > 0 ? staged : Math.max(0, remainingOf(row))
}

function clickAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  const spec = meta.actionForms?.[action]
  if (!spec) {
    void executeAction(action, row, {})
    return
  }
  const values: Record<string, string> = {}
  for (const field of spec.fields) {
    if (field.defaultFrom === 'remaining') {
      values[field.key] = String(Math.max(0, remainingOf(row)))
    } else if (field.defaultFrom === 'staged') {
      values[field.key] = String(stagedOf(row))
    } else if (field.default !== undefined) {
      values[field.key] = String(field.default)
    } else {
      values[field.key] = ''
    }
  }
  actionDialog.value = { action, row, spec, values }
}

function closeActionDialog() {
  actionDialog.value = null
}

async function submitActionDialog() {
  const dialog = actionDialog.value
  if (!dialog) return
  const payload: Record<string, unknown> = {}
  for (const field of dialog.spec.fields) {
    const raw = dialog.values[field.key] ?? ''
    payload[field.key] = field.type === 'number' ? (raw === '' ? '' : Number(raw)) : raw
  }
  actionDialog.value = null
  await executeAction(dialog.action, dialog.row, payload)
}

async function executeAction(action: string, row: EntryRow, values: Record<string, unknown>) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, values)
    if (!result.ok) throw new Error(result.message)
    if (result.message) showNotice(result.message)
    await reload()
    ledgerTick.value += 1
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.notice-text {
  background: #e6f4ea;
  border: 1px solid #b7dfc4;
  color: #175849;
  border-radius: 8px;
  padding: 9px 14px;
  font-size: 13px;
  line-height: 1.7;
  margin: 0 0 12px;
  white-space: pre-wrap;
}
.receipt-cell {
  font-family: 'IBM Plex Mono', 'PingFang SC', monospace;
  font-size: 12px;
  white-space: nowrap;
}
.action-modal-context {
  margin: 0 0 12px;
  padding: 8px 10px;
  background: #f2f5f0;
  border-radius: 6px;
  font-size: 12.5px;
  color: #344e40;
  line-height: 1.7;
}
.modal textarea {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  resize: vertical;
}
</style>
