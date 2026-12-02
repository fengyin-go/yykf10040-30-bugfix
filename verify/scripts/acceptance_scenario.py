#!/usr/bin/env python3
"""端到端验收剧本：同批 10 袋到货，两笔余料退场 7 / 6 的冲突与修复。

严格按任务给定顺序核对：
  1. 基线缺陷已由 repro_baseline.py 对修复前代码复现（7、6 确认退场都报错）；
  2. 修复后新开剧本：进场 10 袋并确认；7 / 6 两笔提交确认都拿到「退场占量回执」；
  3. 前车按第一笔回执实装 5 袋并暂扣装车结果（司机签字未回），另 2 袋在待装区；
  4. 材料进场列表确认补入 1 袋 → 同批确认入量 11；
  5. 「撤余量」请求与后车「继续原号 6 袋」同时提交；未清点时后车被前车实际占住的袋挡住；
  6. 仓管清点签退 2 袋 + 收到前车装车签字后，后车按原号办完 6 袋；
  7. 重查同批实际总退量 11 袋、仍有效占量 0、没有产生新占量（仍只有两张原回执）；
  8. 分别恢复两张原回执，材料进场页与余料退场页（同一台账口径）显示一致。

用法： python3 acceptance_scenario.py [base_url]
默认 http://127.0.0.1:8012
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8012"
MATERIAL = "验收剧本袋装材料（同批 B-20261202）"
BATCH = "B-20261202"

failures: list[str] = []
checks = 0


def check(name: str, condition: bool, detail: object = "") -> None:
    global checks
    checks += 1
    tag = "PASS" if condition else "FAIL"
    print(f"[{tag}] {name}" + (f" —— {detail}" if detail not in ("", None) else ""))
    if not condition:
        failures.append(f"{name}: {detail}")


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data,
        headers={"Content-Type": "application/json"}, method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {"ok": False, "status": exc.code, "raw": body}


def action(module: str, entry_id: int, act: str, values: dict | None = None) -> dict:
    return call("POST", f"/api/{module}/{entry_id}/actions", {"action": act, "values": values or {}})


def ledger(material: str = MATERIAL) -> dict:
    return call("GET", f"/api/ledger/batches?material={urllib.parse.quote(material)}")["batches"][0]


def list_rows(module: str) -> list[dict]:
    return call("GET", f"/api/{module}?size=200")["items"]


def main() -> int:
    print(f"目标服务：{BASE}")
    health = call("GET", "/api/health")
    check("后端健康检查", health.get("ok") is True, health)

    # ------------------------------------------------------------ 经典路径回归
    print("\n── 回归：普通单笔「确认退场」不再被占量卡死 ──")
    reg_in = call("POST", "/api/material_in", {"values": {
        "材料名称": "经典回归批-袋装", "规格型号": BATCH, "进场数量": 5,
        "登记编号": "MATE-REG-5", "负责人": "材料员", "附注": "经典确认退场回归",
    }})
    reg_in_id = reg_in["entry"]["id"]
    action("material_in", reg_in_id, "确认进场")
    reg_out = call("POST", "/api/material_out", {"values": {
        "材料名称": "经典回归批-袋装", "批次": BATCH, "退场数量": 3, "退场原因": "回归",
        "登记编号": "OUT-REG-3", "负责人": "材料员",
    }})
    reg_id = reg_out["entry"]["id"]
    r_sub = action("material_out", reg_id, "提交确认")
    check("回归笔提交确认拿到回执", r_sub.get("ok") and bool(r_sub["entry"].get("回执编号")),
          r_sub.get("message"))
    r_conf = action("material_out", reg_id, "确认退场")
    check("回归笔确认退场成功（旧缺陷不再复现于正常单）", r_conf.get("ok") is True,
          r_conf.get("message"))
    reg_led = call("GET", "/api/ledger/batches?material=" + urllib.parse.quote("经典回归批-袋装"))["batches"][0]
    check("回归批真实退量=3、占量清零", reg_led["真实退量"] == 3 and reg_led["仍有效占量"] == 0,
          {k: reg_led[k] for k in ("确认入量", "真实退量", "仍有效占量")})

    # ------------------------------------------------------------ 剧本开场：10 袋
    print("\n── 步骤 1：材料进场 10 袋并确认 ──")
    in10 = call("POST", "/api/material_in", {"values": {
        "材料名称": MATERIAL, "规格型号": f"批次 {BATCH} / 袋装", "进场数量": 10,
        "供应商": "验收供应商", "登记编号": "MATE-B20261202-10",
        "负责人": "材料员老周", "附注": "只到货 10 袋",
    }})
    in10_id = in10["entry"]["id"]
    c_in10 = action("material_in", in10_id, "确认进场")
    check("10 袋进场确认成功", c_in10.get("ok") is True, c_in10.get("message"))

    print("\n── 步骤 2：同批两笔申请 7 与 6，提交确认都拿到占量回执 ──")
    out7 = call("POST", "/api/material_out", {"values": {
        "材料名称": MATERIAL, "批次": BATCH, "退场数量": 7, "退场原因": "同批余料退场-前车",
        "退场日期": "2026-12-02", "登记编号": "OUT-B20261202-07",
        "负责人": "材料员小吴", "附注": "第一笔 7 袋（前车）",
    }})
    out6 = call("POST", "/api/material_out", {"values": {
        "材料名称": MATERIAL, "批次": BATCH, "退场数量": 6, "退场原因": "同批余料退场-后车",
        "退场日期": "2026-12-02", "登记编号": "OUT-B20261202-06",
        "负责人": "材料员小郑", "附注": "第二笔 6 袋（后车）",
    }})
    r1_id, r2_id = out7["entry"]["id"], out6["entry"]["id"]
    s1 = action("material_out", r1_id, "提交确认")
    s2 = action("material_out", r2_id, "提交确认")
    check("第一笔 7 提交确认成功并返回回执", s1.get("ok") and bool(s1["entry"].get("回执编号")),
          s1.get("message"))
    check("第二笔 6 提交确认成功并返回回执", s2.get("ok") and bool(s2["entry"].get("回执编号")),
          s2.get("message"))
    no1 = s1["entry"]["回执编号"]
    no2 = s2["entry"]["回执编号"]
    check("两张回执号不同且分别绑定原单", no1 != no2 and s1["entry"]["退场数量"] == 7
          and s2["entry"]["退场数量"] == 6, {"no1": no1, "no2": no2})

    led0 = ledger()
    check("开场台账：确认入量 10 / 真实退量 0 / 仍有效占量 13（7+6）",
          led0["确认入量"] == 10 and led0["真实退量"] == 0 and led0["仍有效占量"] == 13,
          {k: led0[k] for k in ("确认入量", "真实退量", "仍有效占量")})
    scenario_rows = [r for r in list_rows("material_out") if r.get("材料名称") == MATERIAL]
    check("同批只有两张原回执记录（没有因提交产生新单）",
          sorted(r["id"] for r in scenario_rows) == sorted([r1_id, r2_id]),
          [r["id"] for r in scenario_rows])

    # ------------------------------------------------------------ 前车实装 5（暂扣）
    print("\n── 步骤 3：第一笔回执实装前车 5 袋，装车结果暂扣 ──")
    load5 = action("material_out", r1_id, "实装装车", {
        "数量": 5, "车号": "前车·豫A0007", "司机": "", "暂扣": True,
        "备注": "装车点先实际办完这载货",
    })
    check("前车实装 5 袋成功", load5.get("ok") is True, load5.get("message"))
    r1 = load5["entry"]
    check("R1 已实装=5 且装车记录为待签字（暂扣）",
          r1["实装数量"] == 5 and r1["装车签字状态"] == "待签字"
          and r1["装车记录"][-1]["签字状态"] == "待签字"
          and r1["装车记录"][-1]["qty"] == 5,
          {"实装": r1["实装数量"], "签字": r1["装车签字状态"]})
    check("R1 剩余 2 袋记为占量余额与待装区留存",
          r1["占量余额"] == 2 and r1["待装留存"] == 2,
          {"占量余额": r1["占量余额"], "待装留存": r1["待装留存"], "阶段": r1["占量阶段"]})
    led1 = ledger()
    check("实装后台账：确认入量 10 / 真实退量 5 / 仍有效占量 8 / 待装区占留 2",
          led1["确认入量"] == 10 and led1["真实退量"] == 5
          and led1["仍有效占量"] == 8 and led1["待装区实物占留"] == 2
          and led1["在库实物"] == 5,
          {k: led1[k] for k in ("确认入量", "真实退量", "仍有效占量", "待装区实物占留", "在库实物")})

    # ------------------------------------------------------------ 补入 1 袋并确认
    print("\n── 步骤 4：材料进场列表确认补入 1 袋 ──")
    add1 = call("POST", "/api/material_in", {"values": {
        "材料名称": MATERIAL, "规格型号": f"批次 {BATCH} / 袋装补入", "进场数量": 1,
        "供应商": "验收供应商", "登记编号": "MATE-B20261202-ADD1",
        "负责人": "材料员老周", "附注": "补入 1 袋",
    }})
    add1_id = add1["entry"]["id"]
    c_add1 = action("material_in", add1_id, "确认进场")
    check("补入 1 袋确认进场成功", c_add1.get("ok") is True, c_add1.get("message"))
    led_in = ledger()
    check("补入后同批确认入量=11", led_in["确认入量"] == 11 and led_in["待确认入量"] == 0,
          {k: led_in[k] for k in ("确认入量", "待确认入量")})

    # ------------------------------------------------------------ 同时：撤余量 + 后车继续原号
    print("\n── 步骤 5：撤余量与后车继续原号 6 袋同时提交 ──")
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_cancel = pool.submit(action, "material_out", r1_id, "撤余量",
                                 {"数量": 2, "原因": "库管送出撤销该笔未装余量请求",
                                  "申请人": "库管"})
        fut_continue = pool.submit(action, "material_out", r2_id, "继续原号", {})
        cancel_res = fut_cancel.result()
        cont_res = fut_continue.result()

    check("撤余量请求提交成功（仅登记请求，不立即释出）",
          cancel_res.get("ok") is True
          and cancel_res["entry"]["撤销请求"]["状态"] == "待清点"
          and cancel_res["entry"]["占量余额"] == 2,
          cancel_res.get("message"))
    check("未清点时后车继续 6 袋被挡住（ok=False）",
          cont_res.get("ok") is False, cont_res.get("message"))
    blocked_msg = cont_res.get("message", "")
    check("拦截信息指出可办量 4 袋、2 袋被前车待装区实际占住",
          "4" in blocked_msg and ("占住" in blocked_msg or "待装区" in blocked_msg),
          blocked_msg)
    r2_after_block = call("GET", f"/api/material_out/{r2_id}")
    check("被挡后 R2 原号/原数量不变、未产生装车记录",
          r2_after_block["回执编号"] == no2 and r2_after_block["退场数量"] == 6
          and r2_after_block["实装数量"] == 0 and not r2_after_block.get("装车记录"),
          {"回执": r2_after_block["回执编号"], "实装": r2_after_block["实装数量"]})
    r1_after_cancel = call("GET", f"/api/material_out/{r1_id}")
    check("撤单请求不影响已装 5 袋、也不提前释放 2 袋占量",
          r1_after_cancel["实装数量"] == 5 and r1_after_cancel["占量余额"] == 2
          and r1_after_cancel["待装留存"] == 2,
          {"实装": r1_after_cancel["实装数量"], "余额": r1_after_cancel["占量余额"]})

    # 已装袋数不能随撤单变回库存：直接撤回整笔必须被拒。
    withdraw = action("material_out", r1_id, "撤回记录")
    check("对已装 5 袋的回执执行「撤回记录」被拒绝（已装不回库）",
          withdraw.get("ok") is False and "不能" in withdraw.get("message", ""),
          withdraw.get("message"))

    led_block = ledger()
    check("冲突点台账：入 11 / 真退 5 / 有效占量 8（R1 余2 + R2 原6）/ 待装占留 2",
          led_block["确认入量"] == 11 and led_block["真实退量"] == 5
          and led_block["仍有效占量"] == 8 and led_block["待装区实物占留"] == 2,
          {k: led_block[k] for k in ("确认入量", "真实退量", "仍有效占量", "待装区实物占留")})
    rows_now = [r for r in list_rows("material_out") if r.get("材料名称") == MATERIAL]
    check("并发提交后仍只有两张原回执，没有新占量记录",
          sorted(r["id"] for r in rows_now) == sorted([r1_id, r2_id]),
          [{"id": r["id"], "回执": r.get("回执编号")} for r in rows_now])

    # ------------------------------------------------------------ 清点签退 2 + 签字
    print("\n── 步骤 6：仓管清点并签退两袋；收到前车装车签字 ──")
    signoff = action("material_out", r1_id, "清点签退",
                     {"数量": 2, "仓管": "仓管清点员老李", "备注": "待装区两袋清点无误并签退"})
    check("仓管清点签退 2 袋成功", signoff.get("ok") is True, signoff.get("message"))
    r1 = signoff["entry"]
    check("R1 签退释出=2、占量余额=0、待装留存=0、撤销请求已签退释出、回执办结",
          r1["签退释出数量"] == 2 and r1["占量余额"] == 0 and r1["待装留存"] == 0
          and r1["撤销请求"]["状态"] == "已签退释出" and r1["status"] == "已确认"
          and r1["占量阶段"] == "已办结",
          {"释出": r1["签退释出数量"], "阶段": r1["占量阶段"], "撤请求": r1["撤销请求"]["状态"]})
    led_release = ledger()
    check("签退后台账：真实退量仍为 5（释出的 2 袋不重复计退）、签退释出=2、有效占量降到 6",
          led_release["真实退量"] == 5 and led_release["清点签退释出"] == 2
          and led_release["仍有效占量"] == 6 and led_release["待装区实物占留"] == 0
          and led_release["在库实物"] == 6,
          {k: led_release[k] for k in ("真实退量", "清点签退释出", "仍有效占量", "待装区实物占留", "在库实物")})

    sign = action("material_out", r1_id, "装车签字", {"签字人": "前车司机王师傅"})
    check("收到前车司机装车签字成功", sign.get("ok") is True, sign.get("message"))
    r1_signed = call("GET", f"/api/material_out/{r1_id}")
    check("签字后 R1 5 袋装车记录已签字且数量不变（实装仍 5）",
          r1_signed["装车签字状态"] == "已签字"
          and all(rec["签字状态"] == "已签字" for rec in r1_signed["装车记录"])
          and r1_signed["实装数量"] == 5,
          {"签字状态": r1_signed["装车签字状态"], "实装": r1_signed["实装数量"]})

    # ------------------------------------------------------------ 后车原号继续 6
    print("\n── 步骤 7：后车按原号继续 6 袋 ──")
    cont = action("material_out", r2_id, "继续原号", {"车号": "后车·豫A0066"})
    check("释出 + 签字后后车按原号继续 6 袋成功", cont.get("ok") is True, cont.get("message"))
    r2 = cont["entry"]
    check("R2 仍用原回执号 / 原 id / 原申请 6，实装=6 并生成装车记录",
          r2["id"] == r2_id and r2["回执编号"] == no2 and r2["退场数量"] == 6
          and r2["实装数量"] == 6 and r2["装车记录"][-1]["qty"] == 6,
          {"id": r2["id"], "回执": r2["回执编号"], "实装": r2["实装数量"]})

    print("\n── 步骤 8：重查同批总退量与占量 ──")
    led_final = ledger()
    check("最终同批：确认入量 11、实际总退量 11、仍有效占量 0",
          led_final["确认入量"] == 11 and led_final["真实退量"] == 11
          and led_final["仍有效占量"] == 0 and led_final["在库实物"] == 0,
          {k: led_final[k] for k in ("确认入量", "真实退量", "仍有效占量", "在库实物", "清点签退释出")})
    rows_final = [r for r in list_rows("material_out") if r.get("材料名称") == MATERIAL]
    check("没有产生新占量：同批仍只有最初两张回执，回执号不变",
          sorted(r["id"] for r in rows_final) == sorted([r1_id, r2_id])
          and {r["回执编号"] for r in rows_final} == {no1, no2},
          [{"id": r["id"], "回执": r.get("回执编号"), "q": r.get("退场数量")} for r in rows_final])

    # 两处页面各自的列表数据独立汇总，必须与台账一致。
    in_page = [r for r in list_rows("material_in") if r.get("材料名称") == MATERIAL]
    in_page_confirmed = sum(int(r["进场数量"]) for r in in_page if r["status"] == "已确认")
    out_page = [r for r in list_rows("material_out") if r.get("材料名称") == MATERIAL]
    out_page_real = sum(int(r.get("实装数量") or 0) for r in out_page)
    check("材料进场页列表汇总确认入量=11", in_page_confirmed == 11, in_page_confirmed)
    check("余料退场页列表汇总真实退量=11（5+6）", out_page_real == 11, out_page_real)
    all_ledger = call("GET", "/api/ledger/batches")["batches"]
    batch_names = {b["材料名称"] for b in all_ledger}
    check("台账总览（两页面共用接口）包含该批且数字一致",
          MATERIAL in batch_names and any(
              b["材料名称"] == MATERIAL and b["真实退量"] == 11 and b["确认入量"] == 11
              for b in all_ledger),
          [b["材料名称"] for b in all_ledger])

    # ------------------------------------------------------------ 恢复两张原回执
    print("\n── 步骤 9：分别恢复两张原回执 ──")
    restore1 = action("material_out", r1_id, "恢复回执")
    restore2 = action("material_out", r2_id, "恢复回执")
    check("恢复第一笔原回执成功（认本回执实装 5、释出 2）",
          restore1.get("ok") is True and "5" in restore1.get("message", "")
          and restore1["entry"]["回执编号"] == no1
          and restore1["entry"]["退场数量"] == 7,
          restore1.get("message"))
    check("恢复第二笔原回执成功（认本回执实装 6、原号不变）",
          restore2.get("ok") is True and "6" in restore2.get("message", "")
          and restore2["entry"]["回执编号"] == no2
          and restore2["entry"]["退场数量"] == 6,
          restore2.get("message"))
    r1r = call("GET", f"/api/material_out/{r1_id}")
    r2r = call("GET", f"/api/material_out/{r2_id}")
    check("恢复后两张回执：R1=7 原数（实装5+释出2 办结），R2=6 原数（实装6 办结）",
          r1r["退场数量"] == 7 and r1r["实装数量"] == 5 and r1r["签退释出数量"] == 2
          and r1r["占量余额"] == 0 and r1r["status"] == "已确认"
          and r2r["退场数量"] == 6 and r2r["实装数量"] == 6 and r2r["占量余额"] == 0
          and r2r["status"] == "已确认",
          {"R1": {k: r1r.get(k) for k in ("退场数量", "实装数量", "签退释出数量", "占量余额", "status")},
           "R2": {k: r2r.get(k) for k in ("退场数量", "实装数量", "签退释出数量", "占量余额", "status")}})
    led_restored = ledger()
    check("恢复后两处页面口径仍一致：入 11 / 退 11 / 占 0",
          led_restored["确认入量"] == 11 and led_restored["真实退量"] == 11
          and led_restored["仍有效占量"] == 0,
          {k: led_restored[k] for k in ("确认入量", "真实退量", "仍有效占量")})

    print("\n" + "=" * 72)
    print(f"验收检查 {checks} 项，失败 {len(failures)} 项")
    if failures:
        print("失败项：")
        for item in failures:
            print("  -", item)
        return 1
    print("ACCEPTANCE PASS：7/6 卡死缺陷已修复，冲突剧本全链路核对一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
