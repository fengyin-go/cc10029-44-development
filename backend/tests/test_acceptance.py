"""验收链路测试：按试教证据筛选可验收任务、冲突检测、幂等受理与历史回查。

覆盖需求要点：
- 每条进展归到实际完成试教的任务，同方案 J-31/J-32 证据不能跨任务补足；
- 教研室确认进展 → 同步任务验收待办 → 执行人员从清单提请验收；
- 撤回最后一笔进展与提交申请冲突时，明确能否继续办理；
- 并发/中断重试只产生一份正式受理结论；
- 已通过验收可回查当时的材料编号与确认结果。
"""
from __future__ import annotations

import threading

import pytest

from app.store import store
from app.services.acceptance import AcceptanceService
from app.services.improve_plan import ImprovePlanService
from app.services.improve_task import ImproveTaskService
from app.services.progress_log import ProgressLogService
from app.services.feedback import FeedbackService


def clear_all() -> None:
    for name in store.module_names():
        store.rows(name).clear()


class AcceptanceFixture:
    """搭建 P-101 方案下 J-31 / J-32 两个执行中任务的测试场景。"""

    def __init__(self) -> None:
        self.fb = FeedbackService()
        self.plan_svc = ImprovePlanService()
        self.task_svc = ImproveTaskService()
        self.progress_svc = ProgressLogService()
        self.svc = AcceptanceService()

    def build(self) -> dict[str, int]:
        clear_all()
        feedback, _ = self.fb.create_entry({
            "反馈对象": "陈老师",
            "反馈要点": "试教参与度不足",
            "改进建议": "分层试教并留存证据",
        })
        self.fb.run_action(feedback["id"], "签收反馈")

        plan, _ = self.plan_svc.create_entry({
            "关联反馈": f"feedback:{feedback['id']}",
            "改进目标": "提升试教参与度",
            "改进措施": "分层试教",
        })
        self.plan_svc.run_action(plan["id"], "审核方案")
        plan_id = plan["id"]

        def make_task(desc: str, person: str) -> int:
            task, _ = self.task_svc.create_entry({
                "任务描述": desc,
                "承接方案": f"plan:{plan_id}",
                "执行人员": person,
            })
            self.task_svc.run_action(task["id"], "认领任务")
            return int(task["id"])

        j31 = make_task("J-31 分层试教", "周老师")
        j32 = make_task("J-32 分层试教", "吴老师")

        def make_log(task_id: int, stage: str, person: str) -> int:
            log, _ = self.progress_svc.create_entry({
                "关联方案": f"plan:{plan_id}",
                "归属任务": f"task:{task_id}",
                "当前阶段": stage,
                "完成情况": "完成一次试教",
                "汇报人员": person,
            })
            self.progress_svc.run_action(log["id"], "确认进展")
            return int(log["id"])

        log_j31 = make_log(j31, "J-31 试教", "周老师")
        log_j32_a = make_log(j32, "J-32 第一次试教", "吴老师")
        log_j32_b = make_log(j32, "J-32 第二次试教", "吴老师")
        return {
            "plan_id": plan_id,
            "j31": j31,
            "j32": j32,
            "log_j31": log_j31,
            "log_j32_a": log_j32_a,
            "log_j32_b": log_j32_b,
        }


class TestCandidateList:
    """可验收任务清单：按本任务的确认进展筛选。"""

    def setup_method(self):
        self.ctx = AcceptanceFixture()
        self.ids = self.ctx.build()

    def test_only_executing_tasks_with_confirmed_own_evidence_are_listed(self):
        candidates = self.ctx.svc.candidate_tasks()
        candidate_ids = {int(row["id"]) for row in candidates}
        assert self.ids["j31"] in candidate_ids
        assert self.ids["j32"] in candidate_ids
        j32 = next(row for row in candidates if row["id"] == self.ids["j32"])
        assert j32["可验收证据数"] == 2
        assert set(j32["证据材料编号"]) == {
            f"PROG-{self.ids['log_j32_a']}", f"PROG-{self.ids['log_j32_b']}"
        }

    def test_j32_confirmed_evidence_cannot_cover_j31(self):
        """J-31 与 J-32 同方案，但 J-32 的已确认记录不能补足 J-31 的材料。"""
        # 撤回 J-31 自己唯一一笔证据
        result, msg = self.ctx.progress_svc.run_action(self.ids["log_j31"], "撤回确认")
        assert result is not None
        # J-31 立刻掉出可验收清单，尽管 J-32 仍有两笔已确认证据
        candidates = self.ctx.svc.candidate_tasks()
        assert self.ids["j31"] not in {int(row["id"]) for row in candidates}
        assert self.ids["j32"] in {int(row["id"]) for row in candidates}
        assert self.ctx.svc.confirmed_evidence(self.ids["j31"]) == []

    def test_task_without_any_evidence_never_candidates(self):
        # 新建一个同方案任务，不登记任何进展
        task, _ = self.ctx.task_svc.create_entry({
            "任务描述": "J-33 无证据任务",
            "承接方案": f"plan:{self.ids['plan_id']}",
            "执行人员": "郑老师",
        })
        self.ctx.task_svc.run_action(task["id"], "认领任务")
        candidates = self.ctx.svc.candidate_tasks()
        assert task["id"] not in {int(row["id"]) for row in candidates}

    def test_keyword_search_filters_candidates(self):
        hits = self.ctx.svc.candidate_tasks(keyword="周老师")
        assert {int(row["id"]) for row in hits} == {self.ids["j31"]}

    def test_evidence_list_marks_confirm_status_and_todo(self):
        detail = self.ctx.svc.task_evidence_list(self.ids["j31"])
        assert detail is not None and detail["可验收"] is True
        assert len(detail["证据列表"]) == 1
        assert detail["证据列表"][0]["材料编号"] == f"PROG-{self.ids['log_j31']}"
        assert detail["证据列表"][0]["确认结果"] == "已确认"
        assert detail["验收待办"][0]["进展记录ID"] == self.ids["log_j31"]


class TestConfirmSyncsTodo:
    """确认进展同步到任务验收待办；撤回再确认保持一致。"""

    def setup_method(self):
        self.ctx = AcceptanceFixture()
        self.ids = self.ctx.build()

    def test_confirm_appends_todo_item(self):
        task = store.find("improve_task", self.ids["j31"])
        assert [item["进展记录ID"] for item in task["验收待办"]] == [self.ids["log_j31"]]

    def test_withdraw_removes_todo_item(self):
        self.ctx.progress_svc.run_action(self.ids["log_j31"], "撤回确认")
        task = store.find("improve_task", self.ids["j31"])
        assert task["验收待办"] == []
        # 补证后重新确认，待办重新出现且不重复
        self.ctx.progress_svc.run_action(self.ids["log_j31"], "确认进展")
        task = store.find("improve_task", self.ids["j31"])
        assert [item["进展记录ID"] for item in task["验收待办"]] == [self.ids["log_j31"]]

    def test_confirm_is_idempotent_on_todo(self):
        # 重复确认被拦截，待办不产生重复项
        result, _ = self.ctx.progress_svc.run_action(self.ids["log_j31"], "确认进展")
        assert result is None
        task = store.find("improve_task", self.ids["j31"])
        assert len(task["验收待办"]) == 1

    def test_withdraw_requires_confirmed_status(self):
        result, msg = self.ctx.progress_svc.run_action(self.ids["log_j31"], "撤回确认")
        assert result is not None
        result2, msg2 = self.ctx.progress_svc.run_action(self.ids["log_j31"], "撤回确认")
        assert result2 is None and "只有已确认" in msg2


class TestSubmitConflict:
    """提交申请与撤回补证的冲突规则。"""

    def setup_method(self):
        self.ctx = AcceptanceFixture()
        self.ids = self.ctx.build()

    def test_submit_then_withdraw_last_evidence_blocks_withdraw(self):
        """执行人员已为 J-31 提交申请后，另一位老师不能撤回被引用的最后证据。"""
        app, msg = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-j31-1"
        )
        assert app is not None and app["status"] == "待受理"
        result, withdraw_msg = self.ctx.progress_svc.run_action(
            self.ids["log_j31"], "撤回确认"
        )
        assert result is None
        assert "已被验收申请" in withdraw_msg
        # 原申请人可以随原来获得的证据继续办理（申请单与证据均未变）
        assert self.ctx.svc.list_applications(self.ids["j31"])[0]["id"] == app["id"]

    def test_withdraw_first_then_submit_is_rejected_until_reconfirm(self):
        """撤回先发生时，提交被拦截：必须等待补证重新确认回到同一任务。"""
        self.ctx.progress_svc.run_action(self.ids["log_j31"], "撤回确认")
        app, msg = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-j31-2"
        )
        assert app is None
        assert "不能随原来获得的证据继续办理" in msg
        assert "等待补证" in msg
        # J-32 的证据不会被 J-31 借用
        assert self.ctx.svc.confirmed_evidence(self.ids["j31"]) == []
        # 补证重新确认后可以再次提请
        self.ctx.progress_svc.run_action(self.ids["log_j31"], "确认进展")
        app2, msg2 = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-j31-3"
        )
        assert app2 is not None and "PROG-" in msg2

    def test_submit_requires_executing_status(self):
        # 已验收任务不能再提请
        store.find("improve_task", self.ids["j31"])["status"] = "已验收"
        app, msg = self.ctx.svc.submit_application(self.ids["j31"], applicant="周老师")
        assert app is None and "只有执行中" in msg

    def test_duplicate_submit_returns_conflict(self):
        app1, _ = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-a"
        )
        app2, msg = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-b"
        )
        assert app2 is None and "已有" in msg and "请勿重复提请" in msg
        assert len(self.ctx.svc.list_applications(self.ids["j31"])) == 1

    def test_retry_with_same_idempotency_key_returns_original(self):
        app1, _ = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="same-key"
        )
        # 模拟网络中断后前端原样重试
        app2, msg = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="same-key"
        )
        assert app2 is not None and app2["id"] == app1["id"]
        assert "重复提交" in msg
        assert len(self.ctx.svc.list_applications(self.ids["j31"])) == 1

    def test_changed_evidence_is_reported_in_receipt(self):
        """清单展示后证据集合变动时，回执说明实际随附的材料编号。"""
        # 先让 J-31 拥有两笔证据，再人为把任务待办回退成旧快照模拟"清单展示后新增确认"
        log2, _ = self.ctx.progress_svc.create_entry({
            "关联方案": f"plan:{self.ids['plan_id']}",
            "归属任务": f"task:{self.ids['j31']}",
            "当前阶段": "J-31 补证试教",
            "完成情况": "补充试教",
            "汇报人员": "周老师",
        })
        self.ctx.progress_svc.run_action(log2["id"], "确认进展")
        task = store.find("improve_task", self.ids["j31"])
        task["验收待办"] = [task["验收待办"][0]]  # 清单仍展示旧的一笔
        app, msg = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-change"
        )
        assert app is not None and "证据发生过变动" in msg
        assert {item["材料编号"] for item in app["提交证据"]} == {
            f"PROG-{self.ids['log_j31']}", f"PROG-{log2['id']}"
        }


class TestAcceptance:
    """正式受理：唯一结论、幂等、历史回查。"""

    def setup_method(self):
        self.ctx = AcceptanceFixture()
        self.ids = self.ctx.build()

    def test_accept_creates_single_case_and_moves_task(self):
        app, _ = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-acc"
        )
        accepted, msg = self.ctx.svc.accept_application(app["id"])
        assert accepted is not None and accepted["status"] == "已受理"
        assert accepted["受理编号"].startswith("ACC-")
        assert store.find("improve_task", self.ids["j31"])["status"] == "已验收"
        cases = self.ctx.svc.list_cases(self.ids["j31"])
        assert len(cases) == 1
        snapshot = cases[0]["材料快照"]
        assert snapshot[0]["材料编号"] == f"PROG-{self.ids['log_j31']}"
        assert snapshot[0]["确认结果"] == "已确认"

    def test_accept_is_idempotent_under_retry(self):
        app, _ = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-retry"
        )
        first, _ = self.ctx.svc.accept_application(app["id"])
        second, msg = self.ctx.svc.accept_application(app["id"])
        assert second is not None and second["受理编号"] == first["受理编号"]
        assert "重试" in msg
        assert len(self.ctx.svc.list_cases(self.ids["j31"])) == 1

    def test_accept_rejected_when_evidence_withdrawn_before_accept(self):
        """申请提交后、受理前若证据失效（绕过引用保护的场景），受理被拦截。"""
        app, _ = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-pre"
        )
        # 直接改状态模拟证据在受理前被撤回（正常路径下撤回会被引用保护拦截）
        log = store.find("progress_log", self.ids["log_j31"])
        log["status"] = "待确认"
        accepted, msg = self.ctx.svc.accept_application(app["id"])
        assert accepted is None and "受理校验未通过" in msg and "撤回补证" in msg
        assert self.ctx.svc.list_cases(self.ids["j31"]) == []
        assert store.find("improve_task", self.ids["j31"])["status"] == "执行中"

    def test_accept_missing_application(self):
        accepted, msg = self.ctx.svc.accept_application(999999)
        assert accepted is None and "不存在" in msg

    def test_case_history_keeps_material_numbers(self):
        app, _ = self.ctx.svc.submit_application(
            self.ids["j32"], applicant="吴老师", idempotency_key="k-history"
        )
        accepted, _ = self.ctx.svc.accept_application(app["id"])
        case = self.ctx.svc.get_case(
            self.ctx.svc.list_cases(self.ids["j32"])[0]["id"]
        )
        assert case is not None and case["结论"] == "已通过"
        numbers = {item["材料编号"] for item in case["材料快照"]}
        assert numbers == {
            f"PROG-{self.ids['log_j32_a']}", f"PROG-{self.ids['log_j32_b']}"
        }
        # 验收后再变动进展，不影响历史结论快照
        self.ctx.progress_svc.run_action(self.ids["log_j32_a"], "撤回确认")
        case_again = self.ctx.svc.get_case(case["id"])
        assert len(case_again["材料快照"]) == 2


class TestConcurrency:
    """并发提交/受理只允许产生一份正式结论。"""

    def setup_method(self):
        self.ctx = AcceptanceFixture()
        self.ids = self.ctx.build()

    def test_concurrent_submits_create_one_application(self):
        outcomes: list[tuple[dict | None, str]] = []
        barrier = threading.Barrier(4)

        def worker(idx: int) -> None:
            barrier.wait()
            outcomes.append(self.ctx.svc.submit_application(
                self.ids["j31"], applicant="周老师", idempotency_key=f"conc-{idx}"
            ))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        success = [item for item in outcomes if item[0] is not None]
        assert len(success) == 1
        assert len(self.ctx.svc.list_applications(self.ids["j31"])) == 1

    def test_concurrent_accepts_create_one_case(self):
        app, _ = self.ctx.svc.submit_application(
            self.ids["j31"], applicant="周老师", idempotency_key="k-conc-acc"
        )
        outcomes: list[tuple[dict | None, str]] = []
        barrier = threading.Barrier(4)

        def worker() -> None:
            barrier.wait()
            outcomes.append(self.ctx.svc.accept_application(app["id"]))

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        accept_numbers = {
            item[0]["受理编号"] for item in outcomes if item[0] is not None
        }
        assert len(accept_numbers) == 1
        assert len(self.ctx.svc.list_cases(self.ids["j31"])) == 1


class TestTaskActionIntegration:
    """诊改任务模块的「申请验收」动作与验收领域服务联动。"""

    def setup_method(self):
        self.ctx = AcceptanceFixture()
        self.ids = self.ctx.build()

    def test_task_action_requires_own_confirmed_evidence(self):
        # J-31 撤回自己的证据后，任务动作被拦截
        self.ctx.progress_svc.run_action(self.ids["log_j31"], "撤回确认")
        result, msg = self.ctx.task_svc.run_action(self.ids["j31"], "申请验收")
        assert result is None and "等待补证" in msg

    def test_task_action_submits_application_and_is_idempotent(self):
        result, msg = self.ctx.task_svc.run_action(self.ids["j31"], "申请验收")
        assert result is not None and "验收申请已提交" in msg
        # 重复动作走同一幂等键，不产生第二张申请单
        result2, msg2 = self.ctx.task_svc.run_action(self.ids["j31"], "申请验收")
        assert result2 is not None and "重复提交" in msg2
        assert len(self.ctx.svc.list_applications(self.ids["j31"])) == 1
