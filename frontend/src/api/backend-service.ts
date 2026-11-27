import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---------------------------------------------------------------- 验收申请链路

export type AcceptanceCandidate = {
  id: number
  status: string
  任务描述: string
  承接方案: string
  执行人员: string
  可验收证据数: number
  证据材料编号: string[]
  验收待办: Array<Record<string, string | number>>
}

export type EvidenceItem = {
  材料编号: string
  进展记录ID: number
  确认结果: string
  当前阶段: string
  汇报日期: string
  汇报人员: string
}

export type TaskEvidence = {
  task_id: number
  任务描述: string
  承接方案: string
  执行人员: string
  任务状态: string
  可验收: boolean
  证据列表: EvidenceItem[]
  验收待办: Array<Record<string, string | number>>
}

export type AcceptanceApplication = {
  id: number
  task_id: number
  申请人: string
  申请说明: string | null
  status: string
  提交证据: EvidenceItem[]
  受理编号: string | null
  受理说明: string | null
  created_at: string
  accepted_at: string | null
}

export type AcceptanceCase = {
  id: number
  受理编号: string
  task_id: number
  结论: string
  执行人员: string
  材料快照: EvidenceItem[]
  created_at: string
}

async function acceptanceGet<T>(path: string): Promise<T> {
  const response = await request(`/api/acceptance${path}`)
  if (!response.ok) throw new Error('验收数据读取失败')
  return (await response.json()) as T
}

/** 按确认进展筛出可以提请验收的诊改任务清单。 */
export async function listAcceptanceCandidates(keyword = ''): Promise<AcceptanceCandidate[]> {
  const query = keyword ? `?keyword=${encodeURIComponent(keyword)}` : ''
  const data = await acceptanceGet<{ items: AcceptanceCandidate[] }>(`/candidates${query}`)
  return data.items
}

/** 查看某项任务的试教证据与当前确认状态。 */
export async function getTaskEvidence(taskId: number): Promise<TaskEvidence> {
  return acceptanceGet<TaskEvidence>(`/tasks/${taskId}/evidence`)
}

/** 执行人员从清单为任务发起验收申请（幂等键用于中断重试）。 */
export async function submitAcceptance(
  taskId: number,
  applicant: string,
  remark = '',
  idempotencyKey = '',
): Promise<ActionResult> {
  const response = await request('/api/acceptance/applications', {
    method: 'POST',
    body: JSON.stringify({
      task_id: taskId,
      applicant,
      remark,
      idempotency_key: idempotencyKey || undefined,
    }),
  })
  return await response.json()
}

/** 验收待办：申请单列表，可按任务过滤。 */
export async function listAcceptanceApplications(
  taskId?: number,
): Promise<AcceptanceApplication[]> {
  const query = taskId ? `?task_id=${taskId}` : ''
  const data = await acceptanceGet<{ items: AcceptanceApplication[] }>(`/applications${query}`)
  return data.items
}

/** 教研室正式受理（重试幂等，只产生一份结论）。 */
export async function acceptApplication(
  applicationId: number,
  remark = '',
): Promise<ActionResult> {
  const response = await request(`/api/acceptance/applications/${applicationId}/accept`, {
    method: 'POST',
    body: JSON.stringify({ remark }),
  })
  return await response.json()
}

/** 已通过验收的结论台账（含当时的材料编号与确认结果）。 */
export async function listAcceptanceCases(taskId?: number): Promise<AcceptanceCase[]> {
  const query = taskId ? `?task_id=${taskId}` : ''
  const data = await acceptanceGet<{ items: AcceptanceCase[] }>(`/cases${query}`)
  return data.items
}
