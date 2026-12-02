#!/usr/bin/env python3
"""兼容性探针：验证外部调用方可能使用的契约形态。

- 动作数量放在请求体顶层（{"action":"实装","qty":5}）而不是 values 内；
- 使用任务原话里的动作别名（实装 / 撤销该笔 / 清点签退 / 装车签字 / 继续原号）；
- 不带 values 的「继续原号」按回执剩余原号办理。

用法： python3 compat_probe.py [base_url]
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8014"
M = "兼容探针袋装材料（同批 C-COMPAT）"
failures = []
count = 0


def call(method, path, payload=None):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode())


def check(name, cond, detail=""):
    global count
    count += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def create_in(qty, code):
    r = call("POST", "/api/material_in", {"values": {
        "材料名称": M, "规格型号": "C-COMPAT 袋装", "进场数量": qty, "登记编号": code}})
    call("POST", f"/api/material_in/{r['entry']['id']}/actions", {"action": "确认进场"})


def create_out(qty, code):
    r = call("POST", "/api/material_out", {"values": {
        "材料名称": M, "批次": "C-COMPAT", "退场数量": qty, "退场原因": "兼容探针",
        "登记编号": code, "负责人": "探针员"}})
    return r["entry"]["id"]


def main():
    create_in(10, "MATE-COMP-10")
    create_in(1, "MATE-COMP-ADD1")  # 补入 1，同批确认入量 11

    r1 = create_out(7, "OUT-COMP-07")
    r2 = create_out(6, "OUT-COMP-06")
    s1 = call("POST", f"/api/material_out/{r1}/actions", {"action": "提交确认"})
    s2 = call("POST", f"/api/material_out/{r2}/actions", {"action": "提交确认"})
    no1, no2 = s1["entry"]["回执编号"], s2["entry"]["回执编号"]
    check("两笔回执开出", bool(no1) and bool(no2) and no1 != no2, f"{no1}/{no2}")

    # 顶层 qty + 精确动作名「实装」
    l1 = call("POST", f"/api/material_out/{r1}/actions", {"action": "实装", "qty": 5})
    check("顶层 qty 的「实装」5 袋被接受",
          l1.get("ok") and l1["entry"]["实装数量"] == 5
          and l1["entry"]["装车签字状态"] == "待签字", l1.get("message"))

    # 别名「撤销该笔」+ values 数量
    c1 = call("POST", f"/api/material_out/{r1}/actions",
              {"action": "撤销该笔", "values": {"数量": 2, "申请人": "库管"}})
    check("别名「撤销该笔」登记待清点请求且不释放占量",
          c1.get("ok") and c1["entry"]["撤销请求"]["状态"] == "待清点"
          and c1["entry"]["占量余额"] == 2, c1.get("message"))

    # 清点签退释出 2
    k1 = call("POST", f"/api/material_out/{r1}/actions",
              {"action": "清点签退", "values": {"数量": 2, "仓管": "探针仓管"}})
    check("「清点签退」释出 2、R1 办结",
          k1.get("ok") and k1["entry"]["签退释出数量"] == 2
          and k1["entry"]["占量余额"] == 0 and k1["entry"]["status"] == "已确认",
          k1.get("message"))

    # 司机签字
    g1 = call("POST", f"/api/material_out/{r1}/actions",
              {"action": "装车签字", "values": {"签字人": "探针司机"}})
    check("「装车签字」补登成功", g1.get("ok") and g1["entry"]["装车签字状态"] == "已签字",
          g1.get("message"))

    # 后车不带 values 继续原号 6
    l2 = call("POST", f"/api/material_out/{r2}/actions", {"action": "继续原号"})
    check("后车「继续原号」无参数按剩余 6 袋办完且原号不变",
          l2.get("ok") and l2["entry"]["回执编号"] == no2
          and l2["entry"]["实装数量"] == 6 and l2["entry"]["占量余额"] == 0,
          l2.get("message"))

    led = call("GET", f"/api/ledger/batches?material={urllib.parse.quote(M)}")["batches"][0]
    check("探针批终态 入11/退11/占0",
          led["确认入量"] == 11 and led["真实退量"] == 11 and led["仍有效占量"] == 0,
          {k: led[k] for k in ("确认入量", "真实退量", "仍有效占量")})

    print(f"\n兼容探针 {count} 项，失败 {len(failures)} 项")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
