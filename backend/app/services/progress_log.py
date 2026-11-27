"""实施进展领域服务：进展记录、确认、撤回、延期，含跨模块关联方案与任务联动。

验收链路约定：
- 每条进展通过「归属任务」（task:<id>）归到实际完成试教的那项诊改任务；
- 教研室「确认进展」后，确认结果同步写入该任务的「验收待办」；
- 「撤回确认」用于补证场景：若证据已被验收申请引用则禁止撤回，
  否则从任务验收待办移除，保证撤回与申请受理在锁内互斥。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.acceptance import material_no, parse_task_ref
from app.services.cross_module import require_entity
from app.store import store


class ProgressLogService(BaseModuleService):
    MODULE = "progress_log"
    ENTITY = "进展记录"
    OPERATION_TERM = "确认进展"
    LIST_FIELDS = [
        "关联方案", "归属任务", "当前阶段", "完成情况", "遇到困难",
        "汇报日期", "汇报人员", "下一节点", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联方案", "当前阶段", "完成情况"]
    STATUS_ORDER = ["进行中", "待确认", "已确认", "已延期"]
    ACTION_RULES = {
        "确认进展": "已确认",
        "撤回确认": "待确认",
        "申请延期": "已延期",
        "标记完成": "已确认",
    }
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """创建进展记录：关联方案引用必须是已审核通过的改进方案。"""
        plan_ref = str(values.get("关联方案", "") or "").strip()
        if plan_ref.startswith("plan:"):
            plan_id_str = plan_ref.split(":", 1)[1]
            try:
                plan_id = int(plan_id_str)
                require_entity("improve_plan", plan_id, "进展记录的关联方案")
            except ValueError:
                pass

        # 归属任务引用必须真实存在（试教证据要落到实际完成试教的任务上）
        task_ref = str(values.get("归属任务", "") or "").strip()
        task_id = parse_task_ref(task_ref)
        if task_id is not None:
            require_entity("improve_task", task_id, "进展记录的归属任务")

        entry, missing = super().create_entry(values)
        if entry is not None:
            entry.setdefault("材料编号", material_no(entry))
            entry.setdefault("确认结果", entry.get("status"))
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """执行动作，含幂等、撤回保护与跨模块联动。"""
        with store.locked():
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

            # 确认进展的幂等保护
            if action == "确认进展":
                if entry.get("status") == "已确认":
                    return None, f"{self.ENTITY} {entry_id} 已是已确认状态，无需重复确认"

            # 申请延期：已确认的不可延期
            if action == "申请延期":
                if entry.get("status") == "已确认":
                    return None, f"{self.ENTITY} {entry_id} 已经确认，不可再申请延期"

            # 撤回确认：只有已确认的证据可以撤回补证
            if action == "撤回确认":
                if entry.get("status") != "已确认":
                    return None, (
                        f"{self.ENTITY} {entry_id} 当前状态为'{entry.get('status')}'，"
                        "只有已确认的进展可以撤回补证"
                    )
                block = self._blocked_by_application(entry)
                if block is not None:
                    return None, block

            result_entry, message = super().run_action(entry_id, action)

            # 确认结果同步到归属任务的验收待办
            if result_entry is not None and parse_task_ref(entry.get("归属任务")) is not None:
                if action in ("确认进展", "标记完成"):
                    entry["材料编号"] = material_no(entry)
                    entry["确认结果"] = "已确认"
                    self._sync_to_task_todo(entry)
                elif action == "撤回确认":
                    entry["确认结果"] = "待确认"
                    self._remove_from_task_todo(entry)

            return result_entry, message

    # ------------------------------------------------------------ 任务待办联动
    def _blocked_by_application(self, entry: dict[str, Any]) -> str | None:
        """证据若已被待受理/已受理的验收申请引用，则不允许撤回。"""
        log_id = int(entry.get("id", 0))
        for app in store.rows("acceptance_application"):
            if app.get("status") not in ("待受理", "已受理"):
                continue
            for item in app.get("提交证据") or []:
                if int(item.get("进展记录ID", 0)) == log_id:
                    return (
                        f"{self.ENTITY} {log_id}（{material_no(entry)}）"
                        f"已被验收申请 {app.get('id')} 引用，不能撤回；"
                        "请先驳回/撤销该申请后再补证"
                    )
        return None

    def _sync_to_task_todo(self, entry: dict[str, Any]) -> None:
        """确认进展：把确认结果追加到归属任务的验收待办（幂等）。"""
        task_id = parse_task_ref(entry.get("归属任务"))
        if task_id is None:
            return
        task = store.find("improve_task", task_id)
        if task is None:
            return
        todo = task.setdefault("验收待办", [])
        if any(int(item.get("进展记录ID", 0)) == int(entry.get("id", 0)) for item in todo):
            return
        todo.append({
            "材料编号": material_no(entry),
            "进展记录ID": int(entry.get("id", 0)),
            "确认结果": "已确认",
            "当前阶段": entry.get("当前阶段", ""),
            "汇报日期": entry.get("汇报日期", ""),
            "汇报人员": entry.get("汇报人员", ""),
        })

    def _remove_from_task_todo(self, entry: dict[str, Any]) -> None:
        """撤回确认：把该证据从归属任务的验收待办移除。"""
        task_id = parse_task_ref(entry.get("归属任务"))
        if task_id is None:
            return
        task = store.find("improve_task", task_id)
        if task is None:
            return
        log_id = int(entry.get("id", 0))
        task["验收待办"] = [
            item for item in (task.get("验收待办") or [])
            if int(item.get("进展记录ID", 0)) != log_id
        ]
