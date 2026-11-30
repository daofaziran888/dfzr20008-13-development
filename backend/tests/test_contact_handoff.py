"""紧急联系人交接 / 代办授权全链路测试。

覆盖业务背景：
- 同一轮救助有甲、乙两位家庭联系人；甲接电话并送出回复，但确认回执迟到；
- 管家为乙授予当前未办事项的代办权限，甲仍可交回先前回复的事实；
- 一轮只有一份有效确认，交接后甲不能再认领后续联络；
- 原通知保留实际拨打的联系人与当时结果，原编号可追溯；
- 发送通知前核对授权回执；未发送补问必须有有效接办人；
- 乙领取未结束事项与新一轮联络；同号码不能为其他老人代办。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.contact_handoff import (
    ATTEMPT_TABLE,
    AUTH_TABLE,
    CONTACT_TABLE,
    SUPPLEMENT_TABLE,
)
from app.main import app
from app.store import store

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_store(seed_store):
    """每个用例使用干净的 seed 数据，并清空交接领域四张表。"""
    for table in (CONTACT_TABLE, AUTH_TABLE, ATTEMPT_TABLE, SUPPLEMENT_TABLE):
        store._tables[table] = []
    yield


def _rescue(elder_id: int = 1):
    resp = client.post("/api/business/emergency-rescue", params={
        "elder_id": elder_id, "rescue_time": "2025-11-26 14:00",
        "rescue_method": "一键呼叫", "response_minutes": 8,
        "result": "突发胸闷，已初步处置"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    return data


def _register_contact(elder_id: int, name: str, phone: str):
    resp = client.post(f"/api/contact/elders/{elder_id}/contacts", params={
        "name": name, "phone": phone, "relation": "子女"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    return data["contact"]


def _contacts(elder_id: int):
    return client.get(f"/api/contact/elders/{elder_id}/contacts").json()["items"]


class TestContactHandoffScenario:
    """完整模拟题目描述的交接全流程。"""

    def test_full_handoff_round_and_next_round(self):
        # 1. 救助发起：自动为老人档案上的紧急联系人（甲）建立首轮授权回执。
        rescue = _rescue(elder_id=1)
        rescue_id, notify_id = rescue["rescue_id"], rescue["notify_id"]
        assert rescue["receipt_no"].startswith("AUTH-")
        assert rescue["handler"] == "张小明"

        notify = client.get(f"/api/family_notify/{notify_id}").json()
        assert notify["联络轮次"] == 1
        assert notify["接办联系人姓名"] == "张小明"
        assert notify["授权回执编号"] == rescue["receipt_no"]

        # 登记第二位家庭联系人乙。
        yi = _register_contact(1, "张小亮", "13900001112")

        # 2. 发送通知前必须核对授权回执，核对通过才能发送。
        check = client.post(f"/api/contact/notifies/{notify_id}/attempts", params={
            "contact_name": "张小明", "phone": "13800001111",
            "method": "电话", "result": "已接听，告知病情",
            "attempt_time": "2025-11-26 14:05"}).json()
        assert check["ok"] is True

        send = client.post(f"/api/family_notify/{notify_id}/actions",
                           json={"action": "发送通知"})
        assert send.json()["ok"] is True
        notify = client.get(f"/api/family_notify/{notify_id}").json()
        assert "已核对" in notify["授权核对结果"]

        # 3. 甲送出回复，但确认回执迟到：回复事实留存，不能认领本轮确认。
        late_reply = client.post(f"/api/contact/notifies/{notify_id}/replies", params={
            "contact_name": "张小明", "phone": "13800001111",
            "reply_content": "已知晓，稍后到院", "late": True}).json()
        assert late_reply["ok"] is True
        assert late_reply["claimed"] is False
        assert "迟到" in late_reply["message"]
        assert client.get(f"/api/family_notify/{notify_id}").json()["有效确认联系人"] == ""

        # 4. 值班人登记待补问，其中一条先发给甲、一条在交接时暂扣。
        q1 = client.post(f"/api/contact/notifies/{notify_id}/supplements",
                         params={"content": "既往病史补充"}).json()["question"]
        q2 = client.post(f"/api/contact/notifies/{notify_id}/supplements",
                         params={"content": "医保信息确认"}).json()["question"]
        assert client.post(f"/api/contact/supplements/{q1['id']}/dispatch").json()["ok"]
        hold = client.post(f"/api/contact/supplements/{q2['id']}/hold").json()
        assert hold["ok"] is True

        # 5. 管家为乙授予当前未办事项的代办权限，取得新的授权回执。
        grant = client.post(f"/api/contact/rescues/{rescue_id}/grant-proxy", params={
            "notify_id": notify_id, "contact_id": yi["id"]}).json()
        assert grant["ok"] is True
        new_receipt = grant["receipt"]["回执编号"]
        assert new_receipt != rescue["receipt_no"]
        assert grant["previous_receipt"] == rescue["receipt_no"]

        notify = client.get(f"/api/family_notify/{notify_id}").json()
        assert notify["接办联系人姓名"] == "张小亮"
        # 原通知保留已经实际拨打的联系人与当时结果，原编号不变。
        assert notify["已拨联系人"] == "张小明 13800001111"
        assert notify["拨打结果"] == "已接听，告知病情"
        assert notify["登记编号"] == f"FAMI-{notify_id:04d}"

        auths = client.get(f"/api/contact/rescues/{rescue_id}/authorizations").json()["items"]
        statuses = {a["回执编号"]: a["授权状态"] for a in auths}
        assert statuses[rescue["receipt_no"]] == "失效"
        assert statuses[new_receipt] == "有效"

        # 6. 交接后甲的新请求不能再认领本轮联络。
        jia_claim = client.post(f"/api/contact/notifies/{notify_id}/replies", params={
            "contact_name": "张小明", "phone": "13800001111",
            "reply_content": "我再确认一下"}).json()
        assert jia_claim["claimed"] is False
        assert "不能再认领" in jia_claim["message"]

        # 7. 乙的确认生效，且本轮始终只有一份有效确认。
        yi_claim = client.post(f"/api/contact/notifies/{notify_id}/replies", params={
            "contact_name": "张小亮", "phone": "13900001112",
            "reply_content": "由我代办，确认知晓"}).json()
        assert yi_claim["claimed"] is True
        assert yi_claim["有效确认联系人"] == "张小亮"
        # 乙再次回复不会产生第二份确认。
        again = client.post(f"/api/contact/notifies/{notify_id}/replies", params={
            "contact_name": "张小亮", "phone": "13900001112",
            "reply_content": "补充确认"}).json()
        assert again["claimed"] is False
        rescue_row = client.get(f"/api/emer_rescue/{rescue_id}").json()
        assert rescue_row["有效确认联系人"] == "张小亮"

        # 8. 已发给甲的补问，甲仍可交回实际发生的回复。
        r1 = client.post(f"/api/contact/supplements/{q1['id']}/reply", params={
            "contact_name": "张小明", "phone": "13800001111",
            "reply_content": "高血压病史8年"}).json()
        assert r1["ok"] is True
        assert r1["question"]["交回回复"] == "高血压病史8年"

        # 9. 暂扣（未发送）的补问改派给乙后才能发送。
        reassign = client.post(f"/api/contact/supplements/{q2['id']}/reassign",
                               params={"contact_id": yi["id"]}).json()
        assert reassign["ok"] is True
        assert reassign["question"]["接办联系人姓名"] == "张小亮"
        assert client.post(f"/api/contact/supplements/{q2['id']}/dispatch").json()["ok"]
        r2 = client.post(f"/api/contact/supplements/{q2['id']}/reply", params={
            "contact_name": "张小亮", "phone": "13900001112",
            "reply_content": "医保电子凭证已备好"}).json()
        assert r2["ok"] is True

        # 10. 下一轮联络由乙领取，原通知仍按原编号可追溯。
        nxt = client.post(f"/api/contact/rescues/{rescue_id}/next-round").json()
        assert nxt["ok"] is True
        assert nxt["round"] == 2
        assert nxt["notify"]["接办联系人姓名"] == "张小亮"
        assert nxt["receipt"]["联络轮次"] == 2
        original = client.get(f"/api/family_notify/{notify_id}").json()
        assert original["登记编号"] == f"FAMI-{notify_id:04d}"

        # 11. 全链路核对：实际问过的人、本轮确认归属、下一轮待办归属。
        trace = client.get(f"/api/contact/rescues/{rescue_id}/trace").json()
        assert trace["ok"] is True
        attempted = {(a["联系人"], a["当时结果"]) for a in trace["实际联络事实"]}
        assert ("张小明 13800001111", "已接听，告知病情") in attempted
        assert ("张小明 13800001111", "回复迟到，仅留存回复事实") in attempted
        # 每一轮都只有一份有效确认。
        for overview in trace["轮次总览"]:
            assert len(overview["有效确认联系人"]) <= 1
        round1 = next(o for o in trace["轮次总览"] if o["轮次"] == 1)
        assert round1["有效确认联系人"] == ["张小亮"]
        assert trace["当前有效接办人"] == "张小亮"
        assert trace["下一轮待办归属"] == "张小亮"
        # 授权回执链路可核对办理归属。
        chain = trace["授权回执链路"]
        assert [c["授权状态"] for c in chain] == ["失效", "有效", "有效"]
        assert chain[1]["来源回执"] == chain[0]["回执编号"]


class TestAuthorizationGuards:
    """授权与确认归属的硬性规则。"""

    def test_same_phone_cannot_serve_other_elder(self):
        r1 = _rescue(elder_id=1)
        # 同一号码先成为老人 1 的有效接办人。
        yi = _register_contact(1, "张小亮", "13900001112")
        client.post(f"/api/contact/rescues/{r1['rescue_id']}/grant-proxy", params={
            "notify_id": r1["notify_id"], "contact_id": yi["id"]})

        r2 = _rescue(elder_id=2)
        other = _register_contact(2, "王芳家属", "13900001112")
        resp = client.post(f"/api/contact/rescues/{r2['rescue_id']}/grant-proxy",
                           params={"notify_id": r2["notify_id"],
                                   "contact_id": other["id"]}).json()
        assert resp["ok"] is False
        assert "相同号码" in resp["message"]

    def test_contact_belonging_to_other_elder_rejected(self):
        r1 = _rescue(elder_id=1)
        stranger = _register_contact(2, "王芳家属", "13700002233")
        resp = client.post(f"/api/contact/rescues/{r1['rescue_id']}/grant-proxy",
                           params={"notify_id": r1["notify_id"],
                                   "contact_id": stranger["id"]}).json()
        assert resp["ok"] is False
        assert "只能处理明确交给本人" in resp["message"]

    def test_send_notify_blocked_without_effective_receipt(self):
        r1 = _rescue(elder_id=1)
        notify_id = r1["notify_id"]
        # 使该轮唯一回执失效后，发送动作必须被拦截。
        receipts = client.get(
            f"/api/contact/rescues/{r1['rescue_id']}/authorizations").json()["items"]
        for row in store.rows(AUTH_TABLE):
            if row["回执编号"] == receipts[0]["回执编号"]:
                row["授权状态"] = "失效"
        resp = client.post(f"/api/family_notify/{notify_id}/actions",
                           json={"action": "发送通知"}).json()
        assert resp["ok"] is False
        assert "授权回执" in resp["message"]

    def test_unsent_supplement_requires_effective_handler(self):
        r1 = _rescue(elder_id=1)
        q = client.post(f"/api/contact/notifies/{r1['notify_id']}/supplements",
                        params={"content": "待核实事项"}).json()["question"]
        for row in store.rows(AUTH_TABLE):
            row["授权状态"] = "失效"
        resp = client.post(f"/api/contact/supplements/{q['id']}/dispatch").json()
        assert resp["ok"] is False
        assert "有效接办人" in resp["message"]

    def test_hold_then_reassign_keeps_question_pending(self):
        r1 = _rescue(elder_id=1)
        yi = _register_contact(1, "张小亮", "13900001112")
        q = client.post(f"/api/contact/notifies/{r1['notify_id']}/supplements",
                        params={"content": "待核实事项"}).json()["question"]
        assert client.post(f"/api/contact/supplements/{q['id']}/hold").json()["ok"]
        # 交接完成后再改派。
        grant = client.post(f"/api/contact/rescues/{r1['rescue_id']}/grant-proxy",
                            params={"notify_id": r1["notify_id"],
                                    "contact_id": yi["id"]}).json()
        assert grant["ok"] is True
        # 不能改派给已经失去授权的甲。
        jia = next(c for c in _contacts(1) if c["联系人姓名"] == "张小明")
        bad = client.post(f"/api/contact/supplements/{q['id']}/reassign",
                          params={"contact_id": jia["id"]}).json()
        assert bad["ok"] is False
        good = client.post(f"/api/contact/supplements/{q['id']}/reassign",
                           params={"contact_id": yi["id"]}).json()
        assert good["ok"] is True

    def test_attempt_facts_are_append_only(self):
        r1 = _rescue(elder_id=1)
        notify_id = r1["notify_id"]
        client.post(f"/api/contact/notifies/{notify_id}/attempts", params={
            "contact_name": "张小明", "phone": "13800001111",
            "method": "电话", "result": "第一次未接通"})
        client.post(f"/api/contact/notifies/{notify_id}/attempts", params={
            "contact_name": "张小明", "phone": "13800001111",
            "method": "电话", "result": "第二次已接听"})
        notify = client.get(f"/api/family_notify/{notify_id}").json()
        # 首次拨打事实不被后续记录覆盖。
        assert notify["已拨联系人"] == "张小明 13800001111"
        assert notify["拨打结果"] == "第一次未接通"
        attempts = [a for a in store.rows(ATTEMPT_TABLE)
                    if a["关联通知ID"] == notify_id]
        assert len(attempts) == 2
        assert all(a["不可变更"] for a in attempts)

    def test_next_round_requires_effective_handler(self):
        r1 = _rescue(elder_id=1)
        for row in store.rows(AUTH_TABLE):
            row["授权状态"] = "失效"
        resp = client.post(f"/api/contact/rescues/{r1['rescue_id']}/next-round").json()
        assert resp["ok"] is False
        assert "有效接办人" in resp["message"]

    def test_duplicate_contact_phone_rejected(self):
        first = client.post("/api/contact/elders/1/contacts", params={
            "name": "首位联系人", "phone": "13600001113"}).json()
        assert first["ok"] is True
        resp = client.post("/api/contact/elders/1/contacts", params={
            "name": "重复联系人", "phone": "13600001113"}).json()
        assert resp["ok"] is False
        assert "已登记" in resp["message"]

    def test_grant_proxy_cross_rescue_mismatch_rejected(self):
        r1 = _rescue(elder_id=1)
        r2 = _rescue(elder_id=1)
        yi = _register_contact(1, "张小亮", "13900001112")
        resp = client.post(f"/api/contact/rescues/{r2['rescue_id']}/grant-proxy",
                           params={"notify_id": r1["notify_id"],
                                   "contact_id": yi["id"]}).json()
        assert resp["ok"] is False
        assert "轮次不匹配" in resp["message"]

    def test_non_rescue_notify_keeps_original_flow(self):
        # 无关联救助的家属通知（seed 数据 FAMI-0001）发送不受授权回执限制。
        resp = client.post("/api/family_notify/1/actions",
                           json={"action": "提交确认"}).json()
        assert resp["ok"] is True
        check = client.post("/api/contact/notifies/1/attempts", params={
            "contact_name": "张小明", "phone": "13800001111",
            "result": "回访已沟通"}).json()
        assert check["ok"] is True


class TestEmergencyRescueIntegration:
    """紧急救助链路与新领域规则的集成。"""

    def test_rescue_creates_first_round_receipt(self):
        data = _rescue(elder_id=7)
        notify = client.get(f"/api/family_notify/{data['notify_id']}").json()
        assert notify["联络轮次"] == 1
        assert notify["授权回执编号"] == data["receipt_no"]
        contacts = _contacts(7)
        assert any(c["联系电话"] == "13800007777" and c["授权状态"] == "已授权"
                   for c in contacts)

    def test_rescue_without_emergency_contact_rejected(self):
        # 清空老人的紧急联系字段后，救助无法建立授权回执。
        elder = store.find("elder", 9)
        original = elder.get("紧急联系")
        elder["紧急联系"] = ""
        resp = client.post("/api/business/emergency-rescue", params={
            "elder_id": 9, "rescue_time": "2025-11-26 16:00",
            "rescue_method": "一键呼叫", "response_minutes": 5,
            "result": "已处理"}).json()
        assert resp["ok"] is False
        assert "紧急联系人" in resp["message"]
        elder["紧急联系"] = original
