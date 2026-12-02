<template>
  <section class="ledger-panel" data-testid="batch-ledger-panel">
    <header class="ledger-head">
      <div>
        <h3>同批台账核对</h3>
        <p class="ledger-sub">按同一批材料核对「确认入量 · 真实退量 · 仍有效占量」，材料进场页与余料退场页共用此口径。</p>
      </div>
      <button class="btn" type="button" data-testid="ledger-refresh" @click="load">刷新台账</button>
    </header>

    <p v-if="error" class="error-text" role="alert">台账读取失败：{{ error }}</p>
    <p v-else-if="loading" class="ledger-loading" role="status">正在核对同批台账…</p>

    <template v-else>
      <div class="ledger-totals">
        <article v-for="card in totalCards" :key="card.label" class="ledger-card" :class="card.cls">
          <span class="stat-label">{{ card.label }}</span>
          <strong class="stat-value">{{ card.value }}</strong>
        </article>
      </div>

      <div v-for="batch in batches" :key="batch.材料名称" class="batch-card"
        :data-testid="`batch-card-${batch.材料名称}`" :data-batch="batch.材料名称">
        <div class="batch-title-row">
          <h4 class="batch-name">{{ batch.材料名称 }}</h4>
          <span v-if="batch.异常" class="batch-flag">含异常记录</span>
          <span class="batch-flag neutral">回执 {{ batch.回执数 }} 张</span>
        </div>
        <div class="batch-metrics">
          <span class="bm-item">确认入量 <b :data-testid="`ledger-confirmed-in-${batch.材料名称}`">{{ batch.确认入量 }}</b> 袋</span>
          <span class="bm-item">待确认入量 <b>{{ batch.待确认入量 }}</b> 袋</span>
          <span class="bm-item real">真实退量 <b :data-testid="`ledger-real-out-${batch.材料名称}`">{{ batch.真实退量 }}</b> 袋</span>
          <span class="bm-item">清点签退释出 <b>{{ batch.清点签退释出 }}</b> 袋</span>
          <span class="bm-item occ">仍有效占量 <b :data-testid="`ledger-reservation-${batch.材料名称}`">{{ batch.仍有效占量 }}</b> 袋</span>
          <span class="bm-item">待装区实物占留 <b>{{ batch.待装区实物占留 }}</b> 袋</span>
          <span class="bm-item">在库实物 <b>{{ batch.在库实物 }}</b> 袋</span>
          <span class="bm-item">可新办量 <b>{{ batch.可新办量 }}</b> 袋</span>
        </div>

        <div class="table-scroll ledger-table-scroll">
          <table class="data-table receipt-table">
            <thead>
              <tr>
                <th>退场占量回执</th>
                <th>原申请</th>
                <th>已实装（真实退量）</th>
                <th>清点签退释出</th>
                <th>占量余额</th>
                <th>待装留存</th>
                <th>装车签字</th>
                <th>撤销请求</th>
                <th>回执阶段</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="receipt in batch.receipts" :key="receipt.id"
                :data-testid="`ledger-receipt-${receipt.id}`" :data-receipt-no="receipt.回执编号">
                <td class="receipt-no">{{ receipt.回执编号 || '—' }}</td>
                <td>{{ receipt.退场数量 }}</td>
                <td>{{ receipt.实装数量 }}</td>
                <td>{{ receipt.签退释出数量 }}</td>
                <td>{{ receipt.占量余额 }}</td>
                <td>{{ receipt.待装留存 }}</td>
                <td>{{ receipt.装车签字状态 }}</td>
                <td>{{ receipt.撤销请求状态 || '—' }}</td>
                <td>{{ receipt.占量阶段 }}</td>
              </tr>
              <tr v-if="!batch.receipts.length">
                <td colspan="9" class="empty-state">该批暂无余料退场回执</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <p class="ledger-note">
        核对口径：占量是回执上的待办登记，<strong>待确认占量不能当成已经退完</strong>；只有实际装车 / 确认退场才计入真实退量，
        <strong>已装袋数不随撤单变回库存</strong>；仓管清点签退后释出的余量，同批另一车才能按<strong>原回执号</strong>继续使用，不另产生新占量。
      </p>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { fetchJson } from '@/api/client'
import type { BatchLedger, BatchLedgerResult } from '@/data/types'

const props = defineProps<{ tick?: number; material?: string }>()

const batches = ref<BatchLedger[]>([])
const loading = ref(false)
const error = ref('')

const totalCards = computed(() => {
  const t = batches.value.reduce(
    (acc, b) => ({
      确认入量: acc.确认入量 + b.确认入量,
      真实退量: acc.真实退量 + b.真实退量,
      仍有效占量: acc.仍有效占量 + b.仍有效占量,
      清点签退释出: acc.清点签退释出 + b.清点签退释出,
    }),
    { 确认入量: 0, 真实退量: 0, 仍有效占量: 0, 清点签退释出: 0 },
  )
  return [
    { label: '确认入量合计', value: t.确认入量, cls: '' },
    { label: '真实退量合计', value: t.真实退量, cls: 'real-card' },
    { label: '仍有效占量合计', value: t.仍有效占量, cls: 'occ-card' },
    { label: '清点签退释出合计', value: t.清点签退释出, cls: '' },
  ]
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const query = props.material ? `?material=${encodeURIComponent(props.material)}` : ''
    const payload = await fetchJson<BatchLedgerResult>(`/api/ledger/batches${query}`)
    batches.value = payload.batches ?? []
  } catch (loadError) {
    error.value = loadError instanceof Error ? loadError.message : '台账读取失败'
  } finally {
    loading.value = false
  }
}

watch(() => props.tick, () => void load())
onMounted(load)
</script>

<style scoped>
.ledger-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin: 4px 0 16px;
}
.ledger-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.ledger-head h3 {
  margin: 0;
  font-size: 16px;
}
.ledger-sub {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 12px;
}
.ledger-loading {
  color: var(--muted);
  font-size: 13px;
}
.ledger-totals {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin: 12px 0;
}
.ledger-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 12px;
  background: #fafbfc;
}
.ledger-card.real-card {
  border-top: 3px solid #175849;
}
.ledger-card.occ-card {
  border-top: 3px solid #ab6e29;
}
.ledger-card .stat-value {
  font-size: 22px;
}
.batch-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
  background: #fcfdfc;
}
.batch-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.batch-name {
  margin: 0;
  font-size: 14px;
}
.batch-flag {
  font-size: 11px;
  border-radius: 999px;
  padding: 2px 8px;
  background: #fdecec;
  color: #b42318;
}
.batch-flag.neutral {
  background: #e6ede7;
  color: #344e40;
}
.batch-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin: 8px 0;
  font-size: 12.5px;
  color: #334155;
}
.bm-item b {
  font-size: 15px;
  font-family: 'IBM Plex Mono', monospace;
}
.bm-item.real b {
  color: #175849;
}
.bm-item.occ b {
  color: #ab6e29;
}
.ledger-table-scroll {
  border: 1px solid var(--border);
  border-radius: 8px;
  max-height: 320px;
  overflow: auto;
}
.receipt-table th {
  position: sticky;
  top: 0;
  z-index: 1;
}
.receipt-no {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  white-space: nowrap;
}
.ledger-note {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.7;
}
</style>
