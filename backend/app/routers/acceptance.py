"""验收申请专用路由：可验收任务清单、证据列表、申请受理与结论台账。

这些接口不属于通用资源路由，路径固定且先于 /api/{module} 动态路由注册。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.acceptance import acceptance_service

router = APIRouter(prefix="/api/acceptance", tags=["验收申请"])


class ApplicationPayload(BaseModel):
    task_id: int
    applicant: str = Field(default="执行人员")
    remark: str | None = None
    idempotency_key: str | None = None


class AcceptPayload(BaseModel):
    remark: str | None = None


@router.get("/candidates")
def candidates(keyword: str | None = Query(default=None)) -> dict[str, Any]:
    """按确认进展筛出可以提请验收的诊改任务清单。"""
    items = acceptance_service.candidate_tasks(keyword=keyword)
    return {"items": items, "total": len(items)}


@router.get("/tasks/{task_id}/evidence")
def task_evidence(task_id: int) -> dict[str, Any]:
    """执行人员在搜索结果里查看任务的试教证据与当前确认状态。"""
    result = acceptance_service.task_evidence_list(task_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"诊改任务 {task_id} 不存在或已归档")
    return result


@router.post("/applications")
def submit_application(payload: ApplicationPayload) -> dict[str, Any]:
    """执行人员从清单为任务发起验收申请。"""
    application, message = acceptance_service.submit_application(
        payload.task_id,
        applicant=payload.applicant,
        remark=payload.remark,
        idempotency_key=payload.idempotency_key,
    )
    return {"ok": application is not None, "message": message, "entry": application}


@router.get("/applications")
def list_applications(task_id: int | None = Query(default=None)) -> dict[str, Any]:
    """验收待办：申请单列表（可按任务过滤）。"""
    items = acceptance_service.list_applications(task_id=task_id)
    return {"items": items, "total": len(items)}


@router.post("/applications/{application_id}/accept")
def accept_application(application_id: int, payload: AcceptPayload) -> dict[str, Any]:
    """教研室正式受理：只允许产生一份正式受理结论（重试幂等）。"""
    application, message = acceptance_service.accept_application(
        application_id, remark=payload.remark
    )
    return {"ok": application is not None, "message": message, "entry": application}


@router.get("/cases")
def list_cases(task_id: int | None = Query(default=None)) -> dict[str, Any]:
    """已通过验收的结论台账（可按任务过滤）。"""
    items = acceptance_service.list_cases(task_id=task_id)
    return {"items": items, "total": len(items)}


@router.get("/cases/{case_id}")
def get_case(case_id: int) -> dict[str, Any]:
    """回查单笔受理结论：含当时的材料编号和确认结果。"""
    case = acceptance_service.get_case(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"验收结论 {case_id} 不存在")
    return case
