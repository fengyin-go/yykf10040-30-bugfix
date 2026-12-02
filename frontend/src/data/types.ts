export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean | Record<string, unknown> | unknown[] | null
}

export type ActionFormField = {
  key: string
  label: string
  type?: 'text' | 'number' | 'textarea'
  placeholder?: string
  default?: string | number
  /** 数量类字段的默认值：按当前回执剩余可办 / 待装留存计算 */
  defaultFrom?: 'remaining' | 'staged'
  required?: boolean
}

export type ActionFormSpec = {
  title?: string
  fields: ActionFormField[]
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  /** 表格在基础字段之后追加的回执/台账列 */
  extraColumns?: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  /** 需要弹窗填写业务参数（袋数、车号、仓管等）的动作 */
  actionForms?: Record<string, ActionFormSpec>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

export type LedgerReceipt = {
  id: number
  回执编号: string
  登记编号: string
  材料名称: string
  批次: string
  status: string
  占量阶段: string
  退场数量: number
  实装数量: number
  签退释出数量: number
  占量余额: number
  待装留存: number
  装车签字状态: string
  撤销请求状态: string
  负责人: string
}

export type BatchLedger = {
  材料名称: string
  确认入量: number
  待确认入量: number
  真实退量: number
  清点签退释出: number
  仍有效占量: number
  待装区实物占留: number
  在库实物: number
  可新办量: number
  回执数: number
  异常: boolean
  receipts: LedgerReceipt[]
}

export type BatchLedgerResult = {
  ok: boolean
  batches: BatchLedger[]
  totals: Record<string, number>
}
