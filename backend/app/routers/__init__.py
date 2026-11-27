"""业务路由汇总：验收专用路由先注册，避免被通用动态路径抢先匹配。"""
from __future__ import annotations

from app.routers import acceptance, resource

ROUTERS = [acceptance, resource]
