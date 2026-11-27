"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any

from app.seed import SEED_ROWS

# 验收链路专用表：不参与通用资源路由，由验收领域服务单独维护。
ACCEPTANCE_TABLES = ("acceptance_application", "acceptance_case")


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 测试里 clear_all 后仍需要这些表存在
        for name in ACCEPTANCE_TABLES:
            self._tables.setdefault(name, [])
        # 验收申请与证据撤回存在并发冲突，所有"先检查再写入"的流程都要在锁内完成
        self._lock = threading.RLock()

    @contextmanager
    def locked(self) -> Any:
        """串行化领域服务的检查—写入流程，保证并发重试只落一份正式结论。"""
        self._lock.acquire()
        try:
            yield
        finally:
            self._lock.release()

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            if name in ACCEPTANCE_TABLES:
                # 验收申请/结论是内部台账，不计入业务模块看板
                continue
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
