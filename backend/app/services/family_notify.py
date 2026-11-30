"""家属通知领域服务。

发送通知前必须核对联系授权回执：救助联络没有有效回执时暂停发送；
非救助类通知沿用既有发送流程。
"""
from __future__ import annotations

from typing import Any

from app.contact_handoff import check_notify_dispatch_authorization
from app.services.base import BaseModuleService


class FamilyNotifyService(BaseModuleService):
    MODULE = "family_notify"
    ENTITY = "通知记录"
    OPERATION_TERM = "发送通知"
    LIST_FIELDS = [
        "通知事项", "家属联系", "通知方式", "回复状态", "登记编号", "负责人",
        "生效版本", "备注说明", "联络轮次", "接办联系人姓名", "授权回执编号",
        "授权核对结果", "有效确认联系人", "已拨联系人", "拨打结果",
    ]
    REQUIRED_FIELDS = ["通知事项", "家属联系", "通知方式"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发送通知": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "发送通知":
            check = check_notify_dispatch_authorization(entry_id)
            if not check.get("ok"):
                return None, str(check.get("message", "授权回执核对未通过"))
        return super().run_action(entry_id, action)
