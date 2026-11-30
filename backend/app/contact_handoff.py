"""紧急联系人交接与代办授权领域。

围绕同一轮救助联络的「联系人—授权回执—确认归属」建立规则：

- 管家更换联系人时必须取得联系授权回执，回执编号可核对本轮办理归属；
- 有授权的联系人只能处理明确交给本人的救助联络，同一号码不能为其他老人代办；
- 同一轮联络始终只有一份有效确认，交接后原联系人的新请求不能再认领后续联络；
- 原通知保留实际拨打的联系人和当时结果，按原通知编号可追溯；
- 家属通知发送前必须核对联系授权回执；
- 已发出的补问允许交回实际回复，未发送的补问必须仍有有效接办人；
- 联系人交接后，尚未结束的事项与新的联络轮次均由新接办人领取。

数据落在内存仓库的四张表（按需惰性创建，不计入 18 个业务模块）：
family_contact（家属联系人）、contact_authorization（联系授权回执）、
contact_attempt（实际联络/拨打事实）、supplement_question（待补问）。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

CONTACT_TABLE = "family_contact"
AUTH_TABLE = "contact_authorization"
ATTEMPT_TABLE = "contact_attempt"
SUPPLEMENT_TABLE = "supplement_question"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(table: str) -> int:
    return max((int(row.get("id", 0)) for row in store.rows(table)), default=0) + 1


def _fail(message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "message": message, **extra}


def _find_contact(contact_id: int) -> dict[str, Any] | None:
    return store.find(CONTACT_TABLE, contact_id)


def _effective_auth(elder_id: int, rescue_id: int,
                    round_no: int | None = None) -> dict[str, Any] | None:
    """取出该老人该救助（可限定轮次）当前仍有效的授权回执。"""
    candidates = [
        row for row in store.rows(AUTH_TABLE)
        if row.get("关联老人ID") == elder_id
        and row.get("关联救助ID") == rescue_id
        and row.get("授权状态") == "有效"
        and (round_no is None or row.get("联络轮次") == round_no)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda row: int(row.get("id", 0)))


def _parse_emergency_contact(text: str) -> tuple[str, str]:
    """从老人档案「紧急联系」文本（如「张小明 13800001111」）解析姓名与电话。"""
    parts = str(text or "").split()
    name = parts[0] if parts else ""
    phone = next((p for p in parts if any(ch.isdigit() for ch in p)), "")
    return name, phone


def _ensure_primary_contact(elder: dict[str, Any]) -> dict[str, Any] | None:
    """确保老人档案上的紧急联系人已登记为家属联系人，返回联系人记录。"""
    name, phone = _parse_emergency_contact(str(elder.get("紧急联系", "")))
    if not name or not phone:
        return None
    elder_id = int(elder["id"])
    existing = [
        row for row in store.rows(CONTACT_TABLE)
        if row.get("关联老人ID") == elder_id and row.get("联系电话") == phone
    ]
    if existing:
        return existing[0]
    created = register_family_contact(elder_id, name, phone, "紧急联系人")
    return created.get("contact")


# ----------------------------------------------------------------------------
# 家属联系人登记
# ----------------------------------------------------------------------------

def register_family_contact(elder_id: int, name: str, phone: str,
                            relation: str = "家属") -> dict[str, Any]:
    """为老人登记一位家属联系人，新建联系人尚无代办授权。"""
    elder = store.find("elder", elder_id)
    if elder is None:
        return _fail("老人档案不存在")
    name, phone = name.strip(), phone.strip()
    if not name or not phone:
        return _fail("联系人姓名与联系电话不能为空")

    rows = store.rows(CONTACT_TABLE)
    duplicate = [
        row for row in rows
        if row.get("关联老人ID") == elder_id and row.get("联系电话") == phone
    ]
    if duplicate:
        return _fail("该号码已登记为该老人的家属联系人", contact_id=duplicate[0]["id"])

    new_id = _next_id(CONTACT_TABLE)
    contact = {
        "id": new_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "联系人姓名": name,
        "联系电话": phone,
        "与老人关系": relation,
        "登记编号": f"CONT-{new_id:04d}",
        "关联老人ID": elder_id,
        "关联老人姓名": elder.get("姓名", ""),
        "授权状态": "待授权",
        "授权回执编号": "",
        "授权时间": "",
        "负责人": "社区管家",
        "生效版本": "v1",
        "备注说明": "",
    }
    rows.append(contact)
    return {"ok": True, "message": f"已登记家属联系人「{name}」", "contact": contact}


def list_family_contacts(elder_id: int | None = None) -> dict[str, Any]:
    rows = store.rows(CONTACT_TABLE)
    if elder_id is not None:
        rows = [row for row in rows if row.get("关联老人ID") == elder_id]
    return {"ok": True, "items": rows, "total": len(rows)}


# ----------------------------------------------------------------------------
# 联系授权回执（代办授权 / 紧急联系人交接）
# ----------------------------------------------------------------------------

def _create_authorization(elder: dict[str, Any], rescue: dict[str, Any],
                          contact: dict[str, Any], round_no: int,
                          scope: str, source_receipt: str = "") -> dict[str, Any]:
    rows = store.rows(AUTH_TABLE)
    new_id = _next_id(AUTH_TABLE)
    receipt = {
        "id": new_id,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "回执编号": f"AUTH-{new_id:04d}",
        "关联老人ID": int(elder["id"]),
        "关联老人姓名": elder.get("姓名", ""),
        "关联救助ID": int(rescue["id"]),
        "救助编号": rescue.get("登记编号", ""),
        "联络轮次": round_no,
        "联系人ID": int(contact["id"]),
        "联系人姓名": contact.get("联系人姓名", ""),
        "联系电话": contact.get("联系电话", ""),
        "办理归属": contact.get("联系人姓名", ""),
        "授权事项": scope,
        "授权状态": "有效",
        "授权时间": _now(),
        "失效时间": "",
        "交接来源回执编号": source_receipt,
        "负责人": "社区管家",
        "生效版本": "v1",
        "备注说明": "",
    }
    rows.append(receipt)

    contact["授权状态"] = "已授权"
    contact["授权回执编号"] = receipt["回执编号"]
    contact["授权时间"] = receipt["授权时间"]
    contact["status"] = "已确认"
    contact["pending"] = False
    return receipt


def open_rescue_round(elder: dict[str, Any], rescue: dict[str, Any],
                      notify: dict[str, Any], round_no: int = 1) -> dict[str, Any]:
    """救助开轮：为当前紧急联系人建立首轮授权回执，作为通知发送的核对依据。"""
    contact = _ensure_primary_contact(elder)
    if contact is None:
        return _fail("老人档案缺少可联络的紧急联系人，无法建立授权回执")
    receipt = _create_authorization(
        elder, rescue, contact, round_no, "本轮救助联络代办权限")
    notify["联络轮次"] = round_no
    notify["接办联系人ID"] = receipt["联系人ID"]
    notify["接办联系人姓名"] = receipt["联系人姓名"]
    notify["接办联系电话"] = receipt["联系电话"]
    notify["授权回执编号"] = receipt["回执编号"]
    notify["授权核对结果"] = "待核对"
    notify["有效确认联系人"] = ""
    notify["有效确认时间"] = ""
    notify["已拨联系人"] = ""
    notify["拨打结果"] = ""
    rescue["联络轮次"] = round_no
    rescue["有效确认联系人"] = ""
    return {"ok": True, "receipt": receipt}


def grant_contact_proxy(elder_id: int, rescue_id: int, notify_id: int,
                        contact_id: int,
                        scope: str = "当前未办事项的代办权限") -> dict[str, Any]:
    """管家为新联系人授予代办权限（紧急联系人交接），取得新的授权回执。

    交接后旧回执失效、旧联系人标记为已交接；同一轮的有效确认归属随之转到新联系人。
    """
    elder = store.find("elder", elder_id)
    rescue = store.find("emer_rescue", rescue_id)
    notify = store.find("family_notify", notify_id)
    contact = _find_contact(contact_id)
    if elder is None or rescue is None or notify is None:
        return _fail("老人、救助记录或家属通知不存在")
    if contact is None:
        return _fail("家属联系人不存在，无法授予代办权限")
    if int(contact.get("关联老人ID", 0)) != elder_id:
        return _fail(
            f"联系人「{contact.get('联系人姓名', '')}」不属于该老人，"
            "有授权的联系人只能处理明确交给本人的救助联络")
    if int(notify.get("关联救助ID", 0)) != rescue_id:
        return _fail("通知与救助轮次不匹配，不能跨救助授予代办权限")
    if int(rescue.get("关联老人ID", 0)) != elder_id:
        return _fail("救助记录不属于该老人")

    # 同一号码不能持有其他老人的有效代办授权。
    phone = str(contact.get("联系电话", ""))
    foreign = [
        row for row in store.rows(AUTH_TABLE)
        if row.get("授权状态") == "有效"
        and row.get("联系电话") == phone
        and int(row.get("关联老人ID", 0)) != elder_id
    ]
    if foreign:
        other = foreign[0]
        return _fail(
            f"号码 {phone} 已为老人「{other.get('关联老人姓名', '')}」持有有效代办授权，"
            "不能用相同号码为其他老人代办")

    round_no = int(notify.get("联络轮次") or 1)
    previous = _effective_auth(elder_id, rescue_id, round_no)
    source_receipt = ""
    if previous is not None and int(previous.get("联系人ID", 0)) != contact_id:
        previous["授权状态"] = "失效"
        previous["失效时间"] = _now()
        previous["备注说明"] = f"联系人交接给「{contact.get('联系人姓名', '')}」，本回执失效"
        source_receipt = str(previous.get("回执编号", ""))
        old_contact = _find_contact(int(previous["联系人ID"]))
        if old_contact is not None:
            old_contact["授权状态"] = "已交接"

    receipt = _create_authorization(elder, rescue, contact, round_no, scope, source_receipt)

    notify["接办联系人ID"] = contact_id
    notify["接办联系人姓名"] = contact.get("联系人姓名", "")
    notify["接办联系电话"] = phone
    notify["授权回执编号"] = receipt["回执编号"]
    # 交接不改写已实际拨打的事实与原编号。
    return {
        "ok": True,
        "message": f"已向「{contact.get('联系人姓名', '')}」授予{scope}，回执 {receipt['回执编号']}",
        "receipt": receipt,
        "previous_receipt": source_receipt,
        "notify_id": notify_id,
        "round": round_no,
    }


def list_authorizations(elder_id: int | None = None,
                        rescue_id: int | None = None) -> dict[str, Any]:
    rows = store.rows(AUTH_TABLE)
    if elder_id is not None:
        rows = [row for row in rows if row.get("关联老人ID") == elder_id]
    if rescue_id is not None:
        rows = [row for row in rows if row.get("关联救助ID") == rescue_id]
    return {"ok": True, "items": rows, "total": len(rows)}


# ----------------------------------------------------------------------------
# 实际联络事实（拨打记录，不可变更）
# ----------------------------------------------------------------------------

def record_contact_attempt(notify_id: int, contact_name: str, phone: str,
                           method: str, result: str,
                           attempt_time: str | None = None,
                           recorder: str = "值班人") -> dict[str, Any]:
    """登记一次实际联络（拨打/通话结果）。联络事实只追加、不改写。"""
    notify = store.find("family_notify", notify_id)
    if notify is None:
        return _fail("家属通知不存在")
    contact_name, phone = contact_name.strip(), phone.strip()
    if not contact_name or not phone:
        return _fail("联络联系人姓名与电话不能为空")

    rows = store.rows(ATTEMPT_TABLE)
    new_id = _next_id(ATTEMPT_TABLE)
    attempt = {
        "id": new_id,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "登记编号": f"ATTM-{new_id:04d}",
        "关联通知ID": notify_id,
        "通知编号": notify.get("登记编号", ""),
        "关联救助ID": notify.get("关联救助ID", 0),
        "关联老人ID": notify.get("关联老人ID", 0),
        "联络轮次": int(notify.get("联络轮次") or 1),
        "联系人姓名": contact_name,
        "联系电话": phone,
        "联络方式": method,
        "当时结果": result,
        "联络时间": attempt_time or _now(),
        "记录人": recorder,
        "不可变更": True,
    }
    rows.append(attempt)

    # 原通知保留「已经实际拨打的联系人与当时结果」，只保留最早一次的事实。
    if not notify.get("已拨联系人"):
        notify["已拨联系人"] = f"{contact_name} {phone}"
        notify["拨打结果"] = result
    return {"ok": True, "message": "已留存实际联络事实", "attempt": attempt}


# ----------------------------------------------------------------------------
# 家属回复与「一轮一份有效确认」
# ----------------------------------------------------------------------------

def submit_family_reply(notify_id: int, contact_name: str, phone: str,
                        reply_content: str, reply_time: str | None = None,
                        late: bool = False) -> dict[str, Any]:
    """接收家属回复。

    只有当前持有有效授权回执、且回执明确指向本通知所属救助轮次的联系人，
    在回执不迟到且本轮尚无有效确认时，才能认领本轮确认；其余回复只作事实留存。
    """
    notify = store.find("family_notify", notify_id)
    if notify is None:
        return _fail("家属通知不存在")
    contact_name, phone = contact_name.strip(), phone.strip()

    rescue_id = int(notify.get("关联救助ID", 0) or 0)
    elder_id = int(notify.get("关联老人ID", 0) or 0)
    round_no = int(notify.get("联络轮次") or 1)
    attempt_result = "回复迟到，仅留存回复事实" if late else "送出回复"
    record_contact_attempt(notify_id, contact_name, phone, "电话",
                           attempt_result, reply_time)

    auth = _effective_auth(elder_id, rescue_id, round_no) if rescue_id else None
    already = str(notify.get("有效确认联系人", ""))
    reason = ""
    can_claim = False
    if already:
        reason = f"本轮联络已有有效确认（{already}），同一轮只保留一份有效确认"
    elif late:
        reason = "确认回执迟到，回复仅作事实留存，不能认领本轮确认"
    elif auth is None:
        reason = "未核对到该轮次的有效联系授权回执，不能认领确认"
    elif auth.get("联系人姓名") != contact_name or auth.get("联系电话") != phone:
        reason = (
            f"当前有效接办人为「{auth.get('联系人姓名', '')}」，"
            f"「{contact_name}」交接后不能再认领本轮后续联络")
    else:
        can_claim = True

    if not can_claim:
        return {
            "ok": True,
            "claimed": False,
            "message": reason,
            "有效确认联系人": already,
        }

    notify["有效确认联系人"] = contact_name
    notify["有效确认时间"] = reply_time or _now()
    notify["回复状态"] = "已回复"
    rescue = store.find("emer_rescue", rescue_id)
    if rescue is not None:
        rescue["有效确认联系人"] = contact_name
    if auth is not None:
        auth["备注说明"] = (str(auth.get("备注说明", ""))
                           + f" | 本轮确认由「{contact_name}」认领").strip(" |")
    return {
        "ok": True,
        "claimed": True,
        "message": f"「{contact_name}」的回复已认领第 {round_no} 轮有效确认",
        "有效确认联系人": contact_name,
    }


# ----------------------------------------------------------------------------
# 发送通知前的授权回执核对
# ----------------------------------------------------------------------------

def check_notify_dispatch_authorization(notify_id: int) -> dict[str, Any]:
    """发送家属通知前核对联系授权回执（救助联络强制核对，其余通知沿用原流程）。"""
    notify = store.find("family_notify", notify_id)
    if notify is None:
        return _fail("家属通知不存在")
    rescue_id = int(notify.get("关联救助ID", 0) or 0)
    if not rescue_id:
        return {"ok": True, "receipt_no": "",
                "message": "非救助联络，沿用既有发送流程"}
    elder_id = int(notify.get("关联老人ID", 0) or 0)
    round_no = int(notify.get("联络轮次") or 1)
    auth = _effective_auth(elder_id, rescue_id, round_no)
    if auth is None:
        return _fail("未核对到本轮有效联系授权回执，暂停发送家属通知")
    notify["授权回执编号"] = auth["回执编号"]
    notify["授权核对结果"] = f"已核对（{auth['回执编号']}，接办人：{auth['联系人姓名']}）"
    return {"ok": True, "receipt_no": auth["回执编号"],
            "handler": auth["联系人姓名"],
            "message": f"授权回执 {auth['回执编号']} 核对通过"}


# ----------------------------------------------------------------------------
# 待补问：发送、暂扣、改派、交回
# ----------------------------------------------------------------------------

def create_supplement_question(notify_id: int, content: str) -> dict[str, Any]:
    """值班人登记一条待补问，默认接办人为通知当前有效接办人。"""
    notify = store.find("family_notify", notify_id)
    if notify is None:
        return _fail("家属通知不存在")
    if not str(content or "").strip():
        return _fail("补问内容不能为空")
    rescue_id = int(notify.get("关联救助ID", 0) or 0)
    elder_id = int(notify.get("关联老人ID", 0) or 0)
    round_no = int(notify.get("联络轮次") or 1)
    auth = _effective_auth(elder_id, rescue_id, round_no) if rescue_id else None

    rows = store.rows(SUPPLEMENT_TABLE)
    new_id = _next_id(SUPPLEMENT_TABLE)
    question = {
        "id": new_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "登记编号": f"SUPQ-{new_id:04d}",
        "关联通知ID": notify_id,
        "通知编号": notify.get("登记编号", ""),
        "关联救助ID": rescue_id,
        "关联老人ID": elder_id,
        "联络轮次": round_no,
        "补问内容": content.strip(),
        "接办联系人ID": auth["联系人ID"] if auth else notify.get("接办联系人ID", 0),
        "接办联系人姓名": auth["联系人姓名"] if auth else notify.get("接办联系人姓名", ""),
        "接办电话": auth["联系电话"] if auth else notify.get("接办联系电话", ""),
        "发送状态": "待发送",
        "发送时间": "",
        "暂扣时间": "",
        "交回时间": "",
        "交回回复": "",
        "负责人": "值班人",
        "生效版本": "v1",
        "备注说明": "",
    }
    rows.append(question)
    return {"ok": True, "message": "已登记待补问", "question": question}


def _supplement_effective_handler(question: dict[str, Any]) -> dict[str, Any] | None:
    rescue_id = int(question.get("关联救助ID", 0) or 0)
    elder_id = int(question.get("关联老人ID", 0) or 0)
    if not rescue_id:
        return None
    return _effective_auth(elder_id, rescue_id, int(question.get("联络轮次") or 1))


def dispatch_supplement_question(supplement_id: int) -> dict[str, Any]:
    """发送待补问：未发送的补问必须仍有有效接办人，且接办人与回执一致。"""
    question = store.find(SUPPLEMENT_TABLE, supplement_id)
    if question is None:
        return _fail("待补问不存在")
    if question.get("发送状态") != "待发送":
        return _fail(f"补问当前状态为「{question.get('发送状态')}」，不能发送")
    auth = _supplement_effective_handler(question)
    if auth is None:
        return _fail("未发送的补问必须还有有效接办人，当前无有效授权回执")
    if int(auth.get("联系人ID", 0)) != int(question.get("接办联系人ID", 0)):
        return _fail(
            f"补问接办人「{question.get('接办联系人姓名', '')}」已不是有效接办人，"
            f"请改派给当前接办人「{auth.get('联系人姓名', '')}」")
    question["发送状态"] = "已发送"
    question["发送时间"] = _now()
    question["status"] = "已确认"
    return {"ok": True, "message": "补问已发送给有效接办人", "question": question}


def hold_supplement_dispatch(supplement_id: int) -> dict[str, Any]:
    """暂扣一条尚未发送的补问（联系人交接期间暂停发给原接办人）。"""
    question = store.find(SUPPLEMENT_TABLE, supplement_id)
    if question is None:
        return _fail("待补问不存在")
    if question.get("发送状态") != "待发送":
        return _fail("只有尚未发送的补问可以暂扣")
    question["发送状态"] = "已暂扣"
    question["暂扣时间"] = _now()
    return {"ok": True, "message": "已暂扣补问发送，等待新接办人授权生效", "question": question}


def reassign_supplement_question(supplement_id: int, contact_id: int) -> dict[str, Any]:
    """把未发送/已暂扣的补问改派给当前有效接办人。"""
    question = store.find(SUPPLEMENT_TABLE, supplement_id)
    contact = _find_contact(contact_id)
    if question is None or contact is None:
        return _fail("待补问或家属联系人不存在")
    if question.get("发送状态") not in ("待发送", "已暂扣"):
        return _fail("已发送的补问不能改派，只能交回实际回复")
    auth = _supplement_effective_handler(question)
    if auth is None:
        return _fail("当前没有有效授权回执，无法改派补问")
    if int(auth.get("联系人ID", 0)) != contact_id:
        return _fail("只能改派给本轮持有有效授权回执的接办人")
    question["接办联系人ID"] = contact_id
    question["接办联系人姓名"] = contact.get("联系人姓名", "")
    question["接办电话"] = contact.get("联系电话", "")
    question["发送状态"] = "待发送"
    question["暂扣时间"] = ""
    return {"ok": True, "message": f"补问已改派给「{contact.get('联系人姓名', '')}」",
            "question": question}


def submit_supplement_reply(supplement_id: int, contact_name: str, phone: str,
                            reply_content: str) -> dict[str, Any]:
    """交回补问回复。

    已发送给原联系人的补问，交接后仍可由原联系人交回实际发生的回复（只作事实）；
    未发送的补问只接受当前有效接办人的回复。
    """
    question = store.find(SUPPLEMENT_TABLE, supplement_id)
    if question is None:
        return _fail("待补问不存在")
    if question.get("发送状态") == "已交回":
        return _fail("补问回复已交回，不能重复提交")
    contact_name, phone = contact_name.strip(), phone.strip()
    state = str(question.get("发送状态", ""))

    if state == "已发送":
        # 已发出的补问：以实际接办人为准，允许事后交回事实回复。
        if contact_name != question.get("接办联系人姓名") or phone != question.get("接办电话"):
            return _fail("已发送补问只能由当时实际接收的联系人交回回复")
    else:
        auth = _supplement_effective_handler(question)
        if auth is None:
            return _fail("未发送的补问必须还有有效接办人，当前无有效授权回执")
        if auth.get("联系人姓名") != contact_name or auth.get("联系电话") != phone:
            return _fail("未发送的补问只接受当前有效接办人的回复")
        question["发送状态"] = "已发送"
        question["发送时间"] = question.get("发送时间") or _now()

    question["发送状态"] = "已交回"
    question["交回时间"] = _now()
    question["交回回复"] = reply_content
    question["pending"] = False
    question["status"] = "已确认"
    return {"ok": True, "message": "已交回补问实际回复", "question": question}


def list_supplement_questions(notify_id: int | None = None) -> dict[str, Any]:
    rows = store.rows(SUPPLEMENT_TABLE)
    if notify_id is not None:
        rows = [row for row in rows if row.get("关联通知ID") == notify_id]
    return {"ok": True, "items": rows, "total": len(rows)}


# ----------------------------------------------------------------------------
# 新一轮联络与全链路核对
# ----------------------------------------------------------------------------

def open_next_round(rescue_id: int) -> dict[str, Any]:
    """开启下一轮联络，新一轮由当前有效接办人领取，并生成新通知（原编号保留可追溯）。"""
    rescue = store.find("emer_rescue", rescue_id)
    if rescue is None:
        return _fail("救助记录不存在")
    elder_id = int(rescue.get("关联老人ID", 0) or 0)
    elder = store.find("elder", elder_id)
    if elder is None:
        return _fail("关联老人档案不存在")

    prior_notifies = [
        row for row in store.rows("family_notify")
        if int(row.get("关联救助ID", 0) or 0) == rescue_id
    ]
    if not prior_notifies:
        return _fail("该救助尚无首轮通知，无法开启下一轮")
    last_round = max(int(row.get("联络轮次") or 1) for row in prior_notifies)
    new_round = last_round + 1

    auth = _effective_auth(elder_id, rescue_id)
    if auth is None:
        return _fail("当前无有效接办人，不能开启新的联络轮次")
    contact = _find_contact(int(auth["联系人ID"]))
    if contact is None:
        return _fail("有效接办人档案缺失")

    notify_rows = store.rows("family_notify")
    new_id = _next_id("family_notify")
    notify = {
        "id": new_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "通知事项": f"紧急救助后续联络（第{new_round}轮）：{rescue.get('处置结果', '')}",
        "家属联系": f"{contact.get('联系人姓名', '')} {contact.get('联系电话', '')}",
        "通知方式": "电话+短信",
        "回复状态": "待回复",
        "登记编号": f"FAMI-{new_id:04d}",
        "负责人": "社区管家",
        "生效版本": "v1",
        "备注说明": f"救助 {rescue.get('登记编号', rescue_id)} 第{new_round}轮，承接上一轮通知",
        "关联救助ID": rescue_id,
        "关联老人ID": elder_id,
    }
    notify_rows.append(notify)
    new_receipt = _create_authorization(
        elder, rescue, contact, new_round, "新一轮救助联络代办权限",
        source_receipt=str(auth.get("回执编号", "")))
    notify["联络轮次"] = new_round
    notify["接办联系人ID"] = contact["id"]
    notify["接办联系人姓名"] = contact["联系人姓名"]
    notify["接办联系电话"] = contact["联系电话"]
    notify["授权回执编号"] = new_receipt["回执编号"]
    notify["授权核对结果"] = "待核对"
    notify["有效确认联系人"] = ""
    notify["有效确认时间"] = ""
    notify["已拨联系人"] = ""
    notify["拨打结果"] = ""
    rescue["联络轮次"] = new_round
    return {"ok": True, "message": f"第 {new_round} 轮联络由「{contact['联系人姓名']}」领取",
            "notify": notify, "receipt": new_receipt, "round": new_round}


def contact_trace(rescue_id: int) -> dict[str, Any]:
    """核对一次救助联络：实际问过的人、本轮谁能确认、下一轮待办归属。"""
    rescue = store.find("emer_rescue", rescue_id)
    if rescue is None:
        return _fail("救助记录不存在")
    elder_id = int(rescue.get("关联老人ID", 0) or 0)
    notifies = [
        row for row in store.rows("family_notify")
        if int(row.get("关联救助ID", 0) or 0) == rescue_id
    ]
    attempts = [
        row for row in store.rows(ATTEMPT_TABLE)
        if int(row.get("关联救助ID", 0) or 0) == rescue_id
    ]
    receipts = [
        row for row in store.rows(AUTH_TABLE)
        if int(row.get("关联救助ID", 0) or 0) == rescue_id
    ]
    questions = [
        row for row in store.rows(SUPPLEMENT_TABLE)
        if int(row.get("关联救助ID", 0) or 0) == rescue_id
    ]

    current_round = max((int(row.get("联络轮次") or 1) for row in notifies), default=1)
    effective = _effective_auth(elder_id, rescue_id)
    round_notifies = [row for row in notifies
                      if int(row.get("联络轮次") or 1) == current_round]
    confirmers = sorted({
        str(row.get("有效确认联系人", ""))
        for row in round_notifies if row.get("有效确认联系人")
    })
    next_owner = effective.get("联系人姓名", "") if effective else ""

    round_overview: list[dict[str, Any]] = []
    for round_no in sorted({int(row.get("联络轮次") or 1) for row in notifies}):
        round_rows = [row for row in notifies
                      if int(row.get("联络轮次") or 1) == round_no]
        round_auth = _effective_auth(elder_id, rescue_id, round_no)
        round_confirmers = sorted({
            str(row.get("有效确认联系人", ""))
            for row in round_rows if row.get("有效确认联系人")
        })
        round_overview.append({
            "轮次": round_no,
            "通知编号": [row.get("登记编号", "") for row in round_rows],
            "有效确认联系人": round_confirmers,
            "当前接办人": round_auth.get("联系人姓名", "") if round_auth else "",
            "有效回执": round_auth.get("回执编号", "") if round_auth else "",
        })

    return {
        "ok": True,
        "救助编号": rescue.get("登记编号", ""),
        "当前轮次": current_round,
        "实际联络事实": [
            {
                "通知编号": row.get("通知编号", ""),
                "轮次": row.get("联络轮次", 1),
                "联系人": f"{row.get('联系人姓名', '')} {row.get('联系电话', '')}",
                "联络方式": row.get("联络方式", ""),
                "当时结果": row.get("当时结果", ""),
                "联络时间": row.get("联络时间", ""),
            }
            for row in attempts
        ],
        "通知留痕": [
            {
                "通知编号": row.get("登记编号", ""),
                "轮次": row.get("联络轮次", 1),
                "已拨联系人": row.get("已拨联系人", ""),
                "拨打结果": row.get("拨打结果", ""),
                "有效确认联系人": row.get("有效确认联系人", ""),
                "授权回执编号": row.get("授权回执编号", ""),
            }
            for row in notifies
        ],
        "本轮有效确认": confirmers,
        "本轮确认人数": len(confirmers),
        "轮次总览": round_overview,
        "当前有效接办人": next_owner,
        "当前有效回执": effective.get("回执编号", "") if effective else "",
        "授权回执链路": [
            {
                "回执编号": row.get("回执编号", ""),
                "轮次": row.get("联络轮次", 1),
                "联系人": row.get("联系人姓名", ""),
                "授权状态": row.get("授权状态", ""),
                "来源回执": row.get("交接来源回执编号", ""),
            }
            for row in sorted(receipts, key=lambda row: int(row.get("id", 0)))
        ],
        "下一轮待办归属": next_owner,
        "补问清单": [
            {
                "补问编号": row.get("登记编号", ""),
                "通知编号": row.get("通知编号", ""),
                "轮次": row.get("联络轮次", 1),
                "接办人": row.get("接办联系人姓名", ""),
                "发送状态": row.get("发送状态", ""),
                "交回回复": row.get("交回回复", ""),
            }
            for row in questions
        ],
    }
