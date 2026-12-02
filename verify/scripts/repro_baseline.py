#!/usr/bin/env python3
"""基线复现：只到货 10 袋时，同批两笔余料退场申请 7 和 6。

按任务描述的基线步骤打原始（修复前）接口：
  1. 材料进场登记 10 袋并「确认进场」；
  2. 余料退场登记两笔：7 袋、6 袋；
  3. 两笔分别点「提交确认」（都应成功）；
  4. 两笔再点「确认退场」——修复前两笔都应报错，待确认占量残留在原批。

用法： python3 repro_baseline.py [base_url]
默认 http://127.0.0.1:8011
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8011"
MATERIAL = "基线复现袋装材料（同批 B-001）"


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = None
    headers = {"Content-Type": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return {"ok": False, "http_error": exc.code, **json.loads(body)}
        except json.JSONDecodeError:
            return {"ok": False, "http_error": exc.code, "raw": body}


def section(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def main() -> int:
    health = call("GET", "/api/health")
    print("health:", health)

    section("步骤 1：材料进场 10 袋并确认进场")
    rin = call("POST", "/api/material_in", {"values": {
        "材料名称": MATERIAL,
        "规格型号": "批次 B-001 / 袋装",
        "进场数量": 10,
        "供应商": "基线供应商",
        "登记编号": "MATE-B001-10",
        "负责人": "材料员老周",
        "附注": "只到货 10 袋",
    }})
    print("登记进场:", json.dumps(rin, ensure_ascii=False))
    in_id = rin["entry"]["id"]
    conf_in = call("POST", f"/api/material_in/{in_id}/actions", {"action": "确认进场"})
    print("确认进场:", json.dumps(conf_in, ensure_ascii=False))

    section("步骤 2：余料退场登记两笔申请（7 袋、6 袋）")
    r1 = call("POST", "/api/material_out", {"values": {
        "材料名称": MATERIAL,
        "退场数量": 7,
        "退场原因": "同批余料退场-前车",
        "退场日期": "2026-12-02",
        "登记编号": "OUT-B001-07",
        "负责人": "材料员小吴",
        "附注": "第一笔 7 袋（前车）",
    }})
    r2 = call("POST", "/api/material_out", {"values": {
        "材料名称": MATERIAL,
        "退场数量": 6,
        "退场原因": "同批余料退场-后车",
        "退场日期": "2026-12-02",
        "登记编号": "OUT-B001-6",
        "负责人": "材料员小郑",
        "附注": "第二笔 6 袋（后车）",
    }})
    id1, id2 = r1["entry"]["id"], r2["entry"]["id"]
    print(f"第一笔 id={id1}:", json.dumps(r1.get("entry"), ensure_ascii=False))
    print(f"第二笔 id={id2}:", json.dumps(r2.get("entry"), ensure_ascii=False))

    section("步骤 3：两笔分别点「提交确认」（基线现象：都成功）")
    s1 = call("POST", f"/api/material_out/{id1}/actions", {"action": "提交确认"})
    s2 = call("POST", f"/api/material_out/{id2}/actions", {"action": "提交确认"})
    print("第一笔 提交确认 ok=", s1.get("ok"), "|", s1.get("message"))
    print("第二笔 提交确认 ok=", s2.get("ok"), "|", s2.get("message"))

    section("步骤 4：两笔点「确认退场」（基线缺陷：两笔都报错、占量残留）")
    c1 = call("POST", f"/api/material_out/{id1}/actions", {"action": "确认退场"})
    c2 = call("POST", f"/api/material_out/{id2}/actions", {"action": "确认退场"})
    print("第一笔 确认退场 ok=", c1.get("ok"), "| message:", c1.get("message"))
    print("第二笔 确认退场 ok=", c2.get("ok"), "| message:", c2.get("message"))

    section("残留状态核对：两笔仍为待确认，占量挂在原批")
    rows = call("GET", "/api/material_out?size=200")["items"]
    for row in rows:
        if row.get("材料名称") == MATERIAL:
            print(json.dumps({k: row.get(k) for k in (
                "id", "status", "退场数量", "登记编号", "pending", "abnormal")},
                ensure_ascii=False))
    in_rows = call("GET", "/api/material_in?size=200")["items"]
    confirmed_in = sum(int(r.get("进场数量", 0)) for r in in_rows
                       if r.get("材料名称") == MATERIAL and r.get("status") == "已确认")
    pending_occ = sum(int(r.get("退场数量", 0)) for r in rows
                      if r.get("材料名称") == MATERIAL and r.get("status") == "待确认")
    print(f"同批确认入量={confirmed_in}；待确认占量残留={pending_occ}（7+6=13，超过到货 10）")

    baseline_both_stuck = (c1.get("ok") is False and c2.get("ok") is False)
    print("\n基线复现结论:", "PASS —— 7 和 6 两笔确认退场都报错，待确认占量残留"
          if baseline_both_stuck else "UNEXPECTED —— 基线行为与预期不符")
    return 0 if baseline_both_stuck else 1


if __name__ == "__main__":
    raise SystemExit(main())
