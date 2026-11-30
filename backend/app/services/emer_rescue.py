"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class EmerRescueService(BaseModuleService):
    MODULE = "emer_rescue"
    ENTITY = "救助记录"
    OPERATION_TERM = "记录救助"
    LIST_FIELDS = ["求助时间", "求助方式", "响应时长", "处置结果", "登记编号", "负责人",
                   "生效版本", "备注说明", "联络轮次", "有效确认联系人"]
    REQUIRED_FIELDS = ["求助时间", "求助方式", "响应时长"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"记录救助": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
