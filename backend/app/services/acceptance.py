"""验收申请领域服务：按试教证据筛出可提请验收的诊改任务。

业务边界（与需求逐条对应）：

1. 每条试教进展通过 ``归属任务``（task:<id> 引用）归到实际完成试教的诊改任务；
   J-31 与 J-32 即使承接同一改进方案，证据也不能跨任务互相补足。
2. 教研室先在实施进展里「确认进展」，确认结果同步到对应任务的「验收待办」；
   执行人员只能在可验收任务清单里，对本任务名下已确认的证据发起验收申请。
3. 申请受理时对证据做二次校验：若原证据已被撤回补证，申请被拦截并提示
   等待补证回到同一任务；若证据集合与清单展示时相比发生变化，会在回执中
   明确提示本次继续使用的材料编号。
4. 全部"先检查再写入"的流程都在仓库锁内串行执行，并发点击或中断重试
   只允许产生一份正式受理结论；已通过的验收在结论台账中保留材料编号与
   确认结果快照，随时可回查。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

PROGRESS_MODULE = "progress_log"
TASK_MODULE = "improve_task"
APPLICATION_MODULE = "acceptance_application"
CASE_MODULE = "acceptance_case"

# 试教证据只有在「已确认」状态下才能用于提请验收
EVIDENCE_CONFIRMED_STATUS = "已确认"


def parse_task_ref(ref: Any) -> int | None:
    """解析 task:<id> 引用；普通数字字符串也兼容。"""
    text = str(ref or "").strip()
    if text.startswith("task:"):
        text = text.split(":", 1)[1]
    if text.isdigit():
        return int(text)
    return None


def material_no(log: dict[str, Any]) -> str:
    """材料编号：进展记录一旦生成就固定，不随后续撤回/补证改变。"""
    return str(log.get("材料编号") or f"PROG-{log.get('id')}")


class AcceptanceService:
    """诊改任务验收申请与受理的领域服务（不走通用资源路由）。"""

    # ------------------------------------------------------------------ 证据
    def evidence_for_task(self, task_id: int) -> list[dict[str, Any]]:
        """返回归属于指定任务的全部试教进展（按进展 ID 排序）。"""
        logs = [
            row for row in store.rows(PROGRESS_MODULE)
            if parse_task_ref(row.get("归属任务")) == task_id
        ]
        return sorted(logs, key=lambda row: int(row.get("id", 0)))

    def confirmed_evidence(self, task_id: int) -> list[dict[str, Any]]:
        """返回归属于指定任务、且当前仍为已确认的试教证据。"""
        return [
            row for row in self.evidence_for_task(task_id)
            if row.get("status") == EVIDENCE_CONFIRMED_STATUS
        ]

    def _snapshot(self, log: dict[str, Any]) -> dict[str, Any]:
        """生成证据快照：只保留受理结论需要长期留档的字段。"""
        return {
            "材料编号": material_no(log),
            "进展记录ID": int(log.get("id", 0)),
            "确认结果": log.get("确认结果") or log.get("status"),
            "当前阶段": log.get("当前阶段", ""),
            "汇报日期": log.get("汇报日期", ""),
            "汇报人员": log.get("汇报人员", ""),
        }

    # ------------------------------------------------------------ 可验收清单
    def candidate_tasks(self, keyword: str | None = None) -> list[dict[str, Any]]:
        """按确认进展筛出可以提请验收的任务清单。

        只有「执行中」且本任务名下至少有一笔已确认试教证据的任务才入选；
        同方案兄弟任务（如 J-32）的已确认证据不会计入 J-31。
        """
        candidates: list[dict[str, Any]] = []
        for task in store.rows(TASK_MODULE):
            if task.get("status") != "执行中":
                continue
            evidence = self.confirmed_evidence(int(task.get("id", 0)))
            if not evidence:
                continue
            item = dict(task)
            item["可验收证据数"] = len(evidence)
            item["证据材料编号"] = [material_no(log) for log in evidence]
            item["验收待办"] = list(task.get("验收待办") or [])
            candidates.append(item)

        if keyword:
            needle = keyword.strip().casefold()
            candidates = [
                row for row in candidates
                if needle in str(row.get("任务描述", "")).casefold()
                or needle in str(row.get("执行人员", "")).casefold()
                or needle in str(row.get("id", "")).casefold()
            ]
        return candidates

    def task_evidence_list(self, task_id: int) -> dict[str, Any] | None:
        """搜索结果里点开任务后展示的证据列表（含每笔证据的当前确认状态）。"""
        task = store.find(TASK_MODULE, task_id)
        if task is None:
            return None
        evidence = [self._snapshot(log) for log in self.evidence_for_task(task_id)]
        return {
            "task_id": task_id,
            "任务描述": task.get("任务描述"),
            "承接方案": task.get("承接方案"),
            "执行人员": task.get("执行人员"),
            "任务状态": task.get("status"),
            "可验收": task.get("status") == "执行中"
            and any(item["确认结果"] == EVIDENCE_CONFIRMED_STATUS for item in evidence),
            "证据列表": evidence,
            "验收待办": list(task.get("验收待办") or []),
        }

    # -------------------------------------------------------------- 申请受理
    def submit_application(
        self,
        task_id: int,
        applicant: str,
        remark: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """执行人员从清单为任务提交验收申请。

        返回 (申请记录, 回执消息)；校验不通过时申请记录为 None。
        整个检查—写入过程在仓库锁内完成，与「撤回确认」互斥。
        """
        with store.locked():
            task = store.find(TASK_MODULE, task_id)
            if task is None:
                return None, f"诊改任务 {task_id} 不存在或已归档"
            if task.get("status") != "执行中":
                return None, (
                    f"诊改任务 J-{task_id} 当前状态为'{task.get('status')}'，"
                    "只有执行中的任务可以提请验收"
                )

            # 幂等：同一任务的待受理/已受理申请重复提交（含中断重试），直接返回原单
            for app in store.rows(APPLICATION_MODULE):
                if int(app.get("task_id", 0)) != task_id:
                    continue
                if app.get("status") in ("待受理", "已受理"):
                    if idempotency_key and app.get("idempotency_key") == idempotency_key:
                        return app, (
                            f"该任务的验收申请（受理编号 {app.get('受理编号') or '待生成'}）"
                            "已在办理中，本次为重复提交，未重复受理"
                        )
                    return None, (
                        f"诊改任务 J-{task_id} 已有{app.get('status')}的验收申请，"
                        "请勿重复提请"
                    )

            evidence = self.confirmed_evidence(task_id)
            if not evidence:
                # 冲突场景：最后一笔进展刚被另一位老师撤回补证
                return None, (
                    f"诊改任务 J-{task_id} 当前没有已确认的本任务试教证据，"
                    "本次不能随原来获得的证据继续办理；请等待补证进展重新确认、"
                    "证据回到同一任务后再提请验收（同方案其他任务的证据不能代为补足）"
                )

            snapshot = [self._snapshot(log) for log in evidence]

            # 清单展示后证据若发生变化（例如有新确认/有撤回但仍剩证据），如实告知
            changed = self._evidence_changed_since(task, snapshot)
            rows = store.rows(APPLICATION_MODULE)
            app_id = max((int(row.get("id", 0)) for row in rows), default=9000) + 1
            application = {
                "id": app_id,
                "task_id": task_id,
                "idempotency_key": idempotency_key or f"task-{task_id}-{app_id}",
                "申请人": applicant,
                "申请说明": remark or "",
                "status": "待受理",
                "提交证据": snapshot,
                "受理编号": None,
                "受理说明": None,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "accepted_at": None,
            }
            rows.append(application)

            message = (
                f"验收申请已提交（申请单号 {app_id}），随附材料编号："
                f"{'、'.join(item['材料编号'] for item in snapshot)}，"
                "确认结果均为'已确认'，等待教研室正式受理"
            )
            if changed:
                message = (
                    "提示：清单展示后本任务证据发生过变动，本次申请按当前仍有效的"
                    f"已确认证据继续办理，实际随附材料以 {application['受理编号'] or '本单'} "
                    f"快照为准：{'、'.join(item['材料编号'] for item in snapshot)}。" + message
                )
            return application, message

    def _evidence_changed_since(
        self, task: dict[str, Any], current_snapshot: list[dict[str, Any]]
    ) -> bool:
        """比较任务验收待办与本次提交快照，判断清单展示后证据是否变动。"""
        todo = task.get("验收待办") or []
        return [item.get("材料编号") for item in todo] != [
            item["材料编号"] for item in current_snapshot
        ]

    def list_applications(self, task_id: int | None = None) -> list[dict[str, Any]]:
        """验收待办：按任务查看申请单（不传任务则返回全部）。"""
        rows = store.rows(APPLICATION_MODULE)
        if task_id is not None:
            rows = [row for row in rows if int(row.get("task_id", 0)) == task_id]
        return sorted(rows, key=lambda row: int(row.get("id", 0)))

    def accept_application(
        self, application_id: int, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """教研室正式受理：生成唯一受理编号与结论台账，并把任务推到「已验收」。

        幂等：同一申请单重复受理只回传原结论，绝不产生第二份正式受理结论。
        """
        with store.locked():
            application = store.find(APPLICATION_MODULE, application_id)
            if application is None:
                return None, f"验收申请 {application_id} 不存在"

            # 已受理：中断/并发重试直接回传既有正式结论
            existing_cases = [
                case for case in store.rows(CASE_MODULE)
                if case.get("受理编号") == application.get("受理编号")
                and application.get("受理编号") is not None
            ]
            if application.get("status") == "已受理" and existing_cases:
                return application, (
                    f"申请 {application_id} 已正式受理（受理编号 "
                    f"{application['受理编号']}），本次为重试请求，未重复生成结论"
                )

            # 受理前二次核验证据：撤回补证若已导致证据失效，拒绝受理
            task_id = int(application.get("task_id", 0))
            current = self.confirmed_evidence(task_id)
            submitted = application.get("提交证据") or []
            submitted_ids = {int(item.get("进展记录ID", 0)) for item in submitted}
            current_ids = {int(log.get("id", 0)) for log in current}
            if not current or not submitted_ids.issubset(current_ids):
                missing = [
                    item["材料编号"] for item in submitted
                    if int(item.get("进展记录ID", 0)) not in current_ids
                ]
                return None, (
                    "受理校验未通过：材料 "
                    f"{'、'.join(missing) or '全部'} 已被撤回补证，"
                    "请等待补证进展重新确认并回到本任务后重新提请"
                )

            cases = store.rows(CASE_MODULE)
            accept_no = f"ACC-{max((int(row.get('id', 0)) for row in cases), default=9000) + 1}"
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            application["status"] = "已受理"
            application["受理编号"] = accept_no
            application["受理说明"] = remark or "证据齐备，正式受理"
            application["accepted_at"] = now

            # 结论台账：固化受理当时的材料编号与确认结果
            case = {
                "id": max((int(row.get("id", 0)) for row in cases), default=9000) + 1,
                "受理编号": accept_no,
                "task_id": task_id,
                "结论": "已通过",
                "执行人员": application.get("申请人"),
                "材料快照": [dict(item) for item in submitted],
                "created_at": now,
            }
            cases.append(case)

            task = store.find(TASK_MODULE, task_id)
            if task is not None:
                task["status"] = "已验收"
                task["pending"] = False
                task["abnormal"] = False
                task["验收受理编号"] = accept_no

            return application, (
                f"申请 {application_id} 已正式受理，受理编号 {accept_no}，"
                f"任务 J-{task_id} 验收通过；材料编号 "
                f"{'、'.join(item['材料编号'] for item in submitted)} 与确认结果已留档"
            )

    # -------------------------------------------------------------- 结论台账
    def list_cases(self, task_id: int | None = None) -> list[dict[str, Any]]:
        """已通过验收的正式结论列表（可按任务过滤）。"""
        rows = store.rows(CASE_MODULE)
        if task_id is not None:
            rows = [row for row in rows if int(row.get("task_id", 0)) == task_id]
        return sorted(rows, key=lambda row: int(row.get("id", 0)))

    def get_case(self, case_id: int) -> dict[str, Any] | None:
        """回查单笔受理结论：含当时的材料编号和确认结果快照。"""
        return store.find(CASE_MODULE, case_id)


acceptance_service = AcceptanceService()
