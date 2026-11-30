"""紧急联系人交接 / 代办授权接口。

全部业务判断放在 app.contact_handoff 领域模块，路由层只做参数透传。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app import contact_handoff as handoff

router = APIRouter(prefix="/api/contact", tags=["联系人交接"])


@router.post("/elders/{elder_id}/contacts")
def api_register_contact(
    elder_id: int,
    name: str = Query(description="联系人姓名"),
    phone: str = Query(description="联系电话"),
    relation: str = Query(default="家属", description="与老人关系"),
) -> dict[str, Any]:
    """为老人登记一位家属联系人（尚无代办授权）。"""
    return handoff.register_family_contact(elder_id, name, phone, relation)


@router.get("/elders/{elder_id}/contacts")
def api_list_contacts(elder_id: int) -> dict[str, Any]:
    """查看老人的家属联系人与授权状态。"""
    return handoff.list_family_contacts(elder_id)


@router.post("/rescues/{rescue_id}/grant-proxy")
def api_grant_proxy(
    rescue_id: int,
    notify_id: int = Query(description="本轮家属通知ID"),
    contact_id: int = Query(description="新接办联系人ID"),
    scope: str = Query(default="当前未办事项的代办权限", description="授权事项"),
) -> dict[str, Any]:
    """紧急联系人交接：管家为新联系人授予代办权限并取得授权回执。"""
    notify = handoff.store.find("family_notify", notify_id)
    if notify is None:
        return {"ok": False, "message": "家属通知不存在"}
    return handoff.grant_contact_proxy(
        int(notify.get("关联老人ID", 0) or 0), rescue_id, notify_id, contact_id, scope)


@router.get("/rescues/{rescue_id}/authorizations")
def api_list_authorizations(rescue_id: int) -> dict[str, Any]:
    """查看一次救助各轮次的授权回执链路（核对办理归属）。"""
    return handoff.list_authorizations(rescue_id=rescue_id)


@router.post("/notifies/{notify_id}/attempts")
def api_record_attempt(
    notify_id: int,
    contact_name: str = Query(description="实际联络的联系人姓名"),
    phone: str = Query(description="实际联络电话"),
    method: str = Query(default="电话", description="联络方式"),
    result: str = Query(description="当时结果"),
    attempt_time: str | None = Query(default=None, description="联络时间"),
) -> dict[str, Any]:
    """登记实际联络（拨打）事实，事实只追加不改写。"""
    return handoff.record_contact_attempt(
        notify_id, contact_name, phone, method, result, attempt_time)


@router.post("/notifies/{notify_id}/replies")
def api_submit_reply(
    notify_id: int,
    contact_name: str = Query(description="回复联系人姓名"),
    phone: str = Query(description="回复电话"),
    reply_content: str = Query(default="", description="回复内容"),
    reply_time: str | None = Query(default=None, description="回复时间"),
    late: bool = Query(default=False, description="确认回执是否迟到"),
) -> dict[str, Any]:
    """接收家属回复，按授权归属判断能否认领本轮有效确认。"""
    return handoff.submit_family_reply(
        notify_id, contact_name, phone, reply_content, reply_time, late)


@router.post("/notifies/{notify_id}/supplements")
def api_create_supplement(
    notify_id: int,
    content: str = Query(description="补问内容"),
) -> dict[str, Any]:
    """值班人登记待补问。"""
    return handoff.create_supplement_question(notify_id, content)


@router.get("/notifies/{notify_id}/supplements")
def api_list_supplements(notify_id: int) -> dict[str, Any]:
    """查看通知下的待补问清单。"""
    return handoff.list_supplement_questions(notify_id)


@router.post("/supplements/{supplement_id}/dispatch")
def api_dispatch_supplement(supplement_id: int) -> dict[str, Any]:
    """发送补问（未发送补问必须仍有有效接办人）。"""
    return handoff.dispatch_supplement_question(supplement_id)


@router.post("/supplements/{supplement_id}/hold")
def api_hold_supplement(supplement_id: int) -> dict[str, Any]:
    """暂扣尚未发送的补问。"""
    return handoff.hold_supplement_dispatch(supplement_id)


@router.post("/supplements/{supplement_id}/reassign")
def api_reassign_supplement(
    supplement_id: int,
    contact_id: int = Query(description="新接办联系人ID"),
) -> dict[str, Any]:
    """把未发送/已暂扣的补问改派给当前有效接办人。"""
    return handoff.reassign_supplement_question(supplement_id, contact_id)


@router.post("/supplements/{supplement_id}/reply")
def api_supplement_reply(
    supplement_id: int,
    contact_name: str = Query(description="交回回复的联系人姓名"),
    phone: str = Query(description="联系电话"),
    reply_content: str = Query(description="实际回复内容"),
) -> dict[str, Any]:
    """交回补问实际回复（已发补问允许原联系人事后交回事实）。"""
    return handoff.submit_supplement_reply(
        supplement_id, contact_name, phone, reply_content)


@router.post("/rescues/{rescue_id}/next-round")
def api_next_round(rescue_id: int) -> dict[str, Any]:
    """开启下一轮联络，由当前有效接办人领取。"""
    return handoff.open_next_round(rescue_id)


@router.get("/rescues/{rescue_id}/trace")
def api_trace(rescue_id: int) -> dict[str, Any]:
    """核对实际问过的人、本轮确认归属与下一轮待办归属。"""
    return handoff.contact_trace(rescue_id)
