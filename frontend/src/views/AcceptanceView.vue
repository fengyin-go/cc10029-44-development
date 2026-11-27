<template>
  <section class="page acceptance-page" data-testid="acceptance-page">
    <header class="page-head">
      <div>
        <h2>按试教证据提请验收</h2>
        <p class="page-desc">
          教研室先在「实施进展」里确认试教证据，确认结果同步到实际完成试教任务的验收待办；
          执行人员在此清单中只能凭本任务名下已确认的证据发起验收申请，同方案其他任务（如 J-32）的证据不能代为补足。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="reload" type="button" @click="reloadAll">刷新清单</button>
      </div>
    </header>

    <p v-if="notice" class="notice" :class="noticeOk ? 'notice-ok' : 'notice-err'" data-testid="notice">
      {{ notice }}
    </p>

    <!-- 1. 可验收任务清单 -->
    <form class="filter-bar" @submit.prevent="reloadCandidates">
      <label class="filter-item">
        <span>按任务 / 执行人员检索</span>
        <input v-model="keyword" data-testid="candidate-keyword" placeholder="如 J-31 或 周老师" />
      </label>
      <button class="btn primary" data-testid="candidate-search" type="submit">搜索可验收任务</button>
      <button class="btn ghost" type="button" @click="keyword = ''; reloadCandidates()">重置</button>
    </form>

    <h3 class="section-title">可提请验收的任务（执行中且本任务有已确认试教证据）</h3>
    <table class="data-table" data-testid="candidate-table">
      <thead>
        <tr>
          <th>任务编号</th>
          <th>任务描述</th>
          <th>执行人员</th>
          <th>承接方案</th>
          <th>可验收证据数</th>
          <th>证据材料编号</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in candidates" :key="row.id" :data-testid="`candidate-${row.id}`">
          <td>J-{{ row.id }}</td>
          <td>{{ row.任务描述 }}</td>
          <td>{{ row.执行人员 }}</td>
          <td>{{ row.承接方案 }}</td>
          <td>{{ row.可验收证据数 }}</td>
          <td>{{ row.证据材料编号.join('、') }}</td>
          <td class="row-actions">
            <button class="link" type="button" :data-testid="`evidence-${row.id}`" @click="openEvidence(row.id)">
              查看证据
            </button>
            <button class="link" type="button" :data-testid="`apply-${row.id}`" @click="openApply(row)">
              发起验收申请
            </button>
          </td>
        </tr>
        <tr v-if="!candidates.length">
          <td colspan="7" class="empty-state">
            暂无可验收任务：任务需处于执行中，且本任务名下至少有一笔已确认的试教证据
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 2. 验收申请待办 -->
    <h3 class="section-title">验收申请待办（教研室受理）</h3>
    <table class="data-table" data-testid="application-table">
      <thead>
        <tr>
          <th>申请单号</th>
          <th>任务</th>
          <th>申请人</th>
          <th>随附材料编号</th>
          <th>状态</th>
          <th>受理编号</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="app in applications" :key="app.id" :data-testid="`application-${app.id}`">
          <td>{{ app.id }}</td>
          <td>J-{{ app.task_id }}</td>
          <td>{{ app.申请人 }}</td>
          <td>{{ app.提交证据.map((e) => e.材料编号).join('、') }}</td>
          <td>{{ app.status }}</td>
          <td>{{ app.受理编号 ?? '—' }}</td>
          <td class="row-actions">
            <button
              v-if="app.status === '待受理'"
              class="link"
              type="button"
              :data-testid="`accept-${app.id}`"
              @click="accept(app.id)"
            >
              正式受理
            </button>
            <span v-else class="muted-text">已出正式结论</span>
          </td>
        </tr>
        <tr v-if="!applications.length">
          <td colspan="7" class="empty-state">暂无验收申请</td>
        </tr>
      </tbody>
    </table>

    <!-- 3. 受理结论台账 -->
    <h3 class="section-title">验收结论台账（已通过验收可回查当时的材料编号与确认结果）</h3>
    <table class="data-table" data-testid="case-table">
      <thead>
        <tr>
          <th>受理编号</th>
          <th>任务</th>
          <th>结论</th>
          <th>执行人员</th>
          <th>材料编号 / 确认结果</th>
          <th>受理时间</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="caseItem in cases" :key="caseItem.id" :data-testid="`case-${caseItem.id}`">
          <td>{{ caseItem.受理编号 }}</td>
          <td>J-{{ caseItem.task_id }}</td>
          <td>{{ caseItem.结论 }}</td>
          <td>{{ caseItem.执行人员 }}</td>
          <td>
            <span v-for="m in caseItem.材料快照" :key="m.材料编号" class="material-chip">
              {{ m.材料编号 }}（{{ m.确认结果 }}）
            </span>
          </td>
          <td>{{ caseItem.created_at }}</td>
        </tr>
        <tr v-if="!cases.length">
          <td colspan="6" class="empty-state">暂无受理结论</td>
        </tr>
      </tbody>
    </table>

    <!-- 证据查看弹窗 -->
    <div v-if="evidencePanel" class="modal-backdrop" data-testid="evidence-modal" @click.self="evidencePanel = null">
      <div class="modal wide-modal">
        <h3>J-{{ evidencePanel.task_id }} 的试教证据</h3>
        <p class="muted-text">
          任务状态：{{ evidencePanel.任务状态 }} ｜ 当前可验收：{{ evidencePanel.可验收 ? '是' : '否（等待本任务证据重新确认）' }}
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>材料编号</th>
              <th>阶段</th>
              <th>汇报人</th>
              <th>汇报日期</th>
              <th>确认结果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="e in evidencePanel.证据列表" :key="e.材料编号">
              <td>{{ e.材料编号 }}</td>
              <td>{{ e.当前阶段 }}</td>
              <td>{{ e.汇报人员 }}</td>
              <td>{{ e.汇报日期 }}</td>
              <td :class="e.确认结果 === '已确认' ? 'status-ok' : 'status-pending'">{{ e.确认结果 }}</td>
            </tr>
          </tbody>
        </table>
        <p class="muted-text">
          说明：仅「已确认」且归属本任务的证据可用于验收；已撤回补证的证据需重新确认并回到本任务后才生效。
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="evidencePanel = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 发起验收申请弹窗 -->
    <div v-if="applyTarget" class="modal-backdrop" data-testid="apply-modal" @click.self="applyTarget = null">
      <form class="modal" @submit.prevent="submitApply">
        <h3>为 J-{{ applyTarget.id }} 发起验收申请</h3>
        <p class="muted-text">
          随附本任务已确认证据：{{ applyTarget.证据材料编号.join('、') }}
        </p>
        <label class="create-field">
          <span>申请人</span>
          <input v-model="applyForm.applicant" data-testid="apply-applicant" required />
        </label>
        <label class="create-field">
          <span>申请说明</span>
          <input v-model="applyForm.remark" data-testid="apply-remark" placeholder="可选" />
        </label>
        <p class="muted-text">
          重复点击或网络中断重试使用同一幂等键，后端只登记一份申请；若证据在此期间被撤回，会收到等待补证提示。
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="applyTarget = null">取消</button>
          <button class="btn primary" data-testid="apply-submit" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '提交验收申请' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  acceptApplication,
  getTaskEvidence,
  listAcceptanceApplications,
  listAcceptanceCandidates,
  listAcceptanceCases,
  submitAcceptance,
} from '@/api/backend-service'
import type {
  AcceptanceApplication,
  AcceptanceCandidate,
  AcceptanceCase,
  TaskEvidence,
} from '@/api/backend-service'

const candidates = ref<AcceptanceCandidate[]>([])
const applications = ref<AcceptanceApplication[]>([])
const cases = ref<AcceptanceCase[]>([])
const keyword = ref('')
const notice = ref('')
const noticeOk = ref(true)
const evidencePanel = ref<TaskEvidence | null>(null)
const applyTarget = ref<AcceptanceCandidate | null>(null)
const applyForm = ref({ applicant: '', remark: '' })
const submitting = ref(false)
// 每个任务固定一个幂等键：双击/中断重试不会产生第二份申请
const idempotencyKeys = new Map<number, string>()

function showNotice(message: string, ok = true) {
  notice.value = message
  noticeOk.value = ok
}

async function reloadCandidates() {
  try {
    candidates.value = await listAcceptanceCandidates(keyword.value.trim())
  } catch (error) {
    showNotice(error instanceof Error ? error.message : '可验收清单读取失败', false)
  }
}

async function reloadApplications() {
  try {
    applications.value = await listAcceptanceApplications()
  } catch (error) {
    showNotice(error instanceof Error ? error.message : '验收待办读取失败', false)
  }
}

async function reloadCases() {
  try {
    cases.value = await listAcceptanceCases()
  } catch (error) {
    showNotice(error instanceof Error ? error.message : '结论台账读取失败', false)
  }
}

async function reloadAll() {
  await Promise.all([reloadCandidates(), reloadApplications(), reloadCases()])
}

async function openEvidence(taskId: number) {
  try {
    evidencePanel.value = await getTaskEvidence(taskId)
  } catch (error) {
    showNotice(error instanceof Error ? error.message : '证据读取失败', false)
  }
}

function openApply(row: AcceptanceCandidate) {
  applyTarget.value = row
  applyForm.value = { applicant: row.执行人员, remark: '' }
  if (!idempotencyKeys.has(row.id)) {
    idempotencyKeys.set(row.id, `ui-task-${row.id}-${Date.now()}`)
  }
}

async function submitApply() {
  if (!applyTarget.value) return
  submitting.value = true
  try {
    const key = idempotencyKeys.get(applyTarget.value.id) ?? ''
    const result = await submitAcceptance(
      applyTarget.value.id,
      applyForm.value.applicant,
      applyForm.value.remark,
      key,
    )
    showNotice(result.message, result.ok)
    if (result.ok) {
      applyTarget.value = null
      await Promise.all([reloadCandidates(), reloadApplications()])
    }
  } catch (error) {
    showNotice(error instanceof Error ? error.message : '验收申请提交失败', false)
  } finally {
    submitting.value = false
  }
}

async function accept(applicationId: number) {
  try {
    const result = await acceptApplication(applicationId)
    showNotice(result.message, result.ok)
    if (result.ok) {
      await Promise.all([reloadCandidates(), reloadApplications(), reloadCases()])
    }
  } catch (error) {
    showNotice(error instanceof Error ? error.message : '受理失败', false)
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.section-title {
  margin: 18px 0 8px;
  font-size: 15px;
}
.notice {
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  margin: 8px 0;
}
.notice-ok {
  background: #ecfdf3;
  border: 1px solid #abefc6;
  color: #067647;
}
.notice-err {
  background: #fef3f2;
  border: 1px solid #fda29b;
  color: #b42318;
}
.muted-text {
  color: var(--muted);
  font-size: 12px;
}
.material-chip {
  display: inline-block;
  background: #f2f4f7;
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 2px 8px;
  margin: 2px 4px 2px 0;
  font-size: 12px;
  white-space: nowrap;
}
.status-ok {
  color: #067647;
}
.status-pending {
  color: #b54708;
}
.wide-modal {
  width: min(760px, 100%);
}
</style>
