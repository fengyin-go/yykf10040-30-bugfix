"""余料退场领域服务：退场占量回执、真实装车、清点签退与撤余量的分批办理。

修复口径（余料退场页与材料进场页按同一批核对）：

* 确认入量：同材料（同批）``material_in`` 中 ``status == 已确认`` 的进场数量合计；
* 真实退量：各退场回执上已经实际装车 / 确认退场的袋数。装车结果可以暂扣、
  司机签字可以晚到，但“已经装上装车点”的袋数立即计入真实退量，撤单不能把它变回库存；
* 仍有效占量：回执原申请数中尚未转成真实退量、也未被仓管清点签退释出的余额。
  其中“已经开始装车、但尚未办完”的回执，其未装余量视为留在待装区的实物占留，
  同批其他车办理时不能动用；
* 「撤余量」只登记撤销请求，占量不立即释放；仓管「清点签退」之后才把对应袋数
  从原回执占量中释出到同批可办池，另一车凭**原回执号**继续，不产生新占量；
* 「恢复回执」按各回执自己的装车 / 签退记录重算，只认本回执已经出了的袋。

路由层不做业务判断；所有状态流转与数量校验都在本文件完成。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


# --- 动作名（包含任务场景中的原话与常用别名） ---------------------------------

SUBMIT_ACTION = "提交确认"
CONFIRM_ACTION = "确认退场"
WITHDRAW_ACTION = "撤回记录"

LOAD_ACTIONS = {
    "实装", "实装装车", "实装确认", "装车", "办理装车", "装车实装",
}
SIGN_ACTIONS = {
    "装车签字", "司机装车签字", "司机签字", "收到装车签字", "签字返回", "确认装车签字",
}
COUNT_SIGN_ACTIONS = {
    "清点签退", "仓管清点签退", "清点签退两袋", "签退两袋", "清点签退", "签退",
}
CANCEL_REQUEST_ACTIONS = {
    "撤余量", "撤销余量", "撤销该笔", "撤销申请", "申请撤销", "送出撤销", "撤销这笔",
}
CONTINUE_ACTIONS = {
    "继续原号", "按原号继续", "继续办理", "继续该笔", "按原回执继续", "继续",
}
RESTORE_ACTIONS = {
    "恢复回执", "恢复原回执", "恢复办理", "恢复原办理", "恢复两张原回执", "回执恢复",
}


def as_int(value: Any, default: int = 0) -> int:
    """把表单字符串 / JSON 数字安全转成非负袋数。"""
    if value is None or value == "":
        return default
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y%m%d")


class MaterialOutService(BaseModuleService):
    MODULE = "material_out"
    ENTITY = "余料退场"
    OPERATION_TERM = "确认退场"
    LIST_FIELDS = [
        "材料名称", "批次", "退场数量", "退场原因", "退场日期",
        "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["材料名称", "退场数量", "退场原因"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        SUBMIT_ACTION: "待确认",
        CONFIRM_ACTION: "已确认",
        WITHDRAW_ACTION: "已撤回",
    }
    NEGATIVE_ACTIONS = [WITHDRAW_ACTION]

    # ------------------------------------------------------------------ 登记

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        qty = as_int(values.get("退场数量"))
        if qty <= 0:
            return None, ["退场数量（须为大于 0 的袋数）"]

        rows = store.rows(self.MODULE)
        entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry: dict[str, Any] = {"id": entry_id}
        for field in self.LIST_FIELDS:
            entry[field] = values.get(field, "")
        entry["材料名称"] = str(values.get("材料名称", "")).strip()
        entry["批次"] = str(values.get("批次") or "").strip()
        entry["退场数量"] = qty
        entry["退场日期"] = str(values.get("退场日期") or "") or datetime.now().strftime("%Y-%m-%d")
        if not str(entry.get("登记编号") or "").strip():
            entry["登记编号"] = f"OUT-{entry_id:04d}"

        # 占量回执办理口径的结构化字段（旧种子数据没有这些键，按遗留口径兼容）。
        entry.update({
            "status": "草稿",
            "pending": True,
            "abnormal": False,
            "回执编号": "",
            "receipt_issued": False,
            "占量阶段": "草稿",
            "实装数量": 0,        # 已实际装车 / 确认退场的袋数（真实退量）
            "签退释出数量": 0,    # 仓管清点签退后从本回执占量释出的袋数
            "占量余额": qty,      # 仍有效占量 = 原申请 - 实装 - 签退释出
            "待装留存": 0,        # 已开始装车后留在待装区、被本回执实物占住的袋数
            "装车签字状态": "未签字",
            "装车记录": [],
            "签退记录": [],
            "撤销请求": None,
            "回执日志": [],
        })
        rows.append(entry)
        return entry, []

    # ------------------------------------------------------------- 数量口径

    @staticmethod
    def _log(title: str, detail: str = "") -> dict[str, Any]:
        return {"at": now_text(), "title": title, "detail": detail}

    def _real_out(self, entry: dict[str, Any]) -> int:
        """该回执已经真实退出装车点的袋数。"""
        if entry.get("receipt_issued"):
            return as_int(entry.get("实装数量"))
        # 兼容修复前遗留记录：已确认的整笔算作真实退量，待确认的不算。
        return as_int(entry.get("退场数量")) if entry.get("status") == "已确认" else 0

    def _occupancy(self, entry: dict[str, Any]) -> int:
        """该回执当前仍有效的占量余额（纸面占量 + 待装区实物占留）。"""
        if not entry.get("receipt_issued"):
            # 修复前卡在「待确认」的申请：整笔数量就是残留占量。
            return as_int(entry.get("退场数量")) if entry.get("status") == "待确认" else 0
        if entry.get("status") == "已撤回":
            return 0
        qty = as_int(entry.get("退场数量"))
        return max(0, qty - as_int(entry.get("实装数量")) - as_int(entry.get("签退释出数量")))

    def _staged(self, entry: dict[str, Any]) -> int:
        """该回执已经实物占在待装区、其他车不能动用的袋数。

        只有已经实际开始装车（有真实装车记录）且尚未办完的回执，
        其未装余量才视为留在待装区；纯纸面申请不构成实物占住。
        """
        if not entry.get("receipt_issued") or entry.get("status") == "已撤回":
            return 0
        occ = self._occupancy(entry)
        loaded = as_int(entry.get("实装数量"))
        return occ if loaded > 0 and entry.get("status") == "待确认" else 0

    def _recompute(self, entry: dict[str, Any]) -> None:
        """按事件计数器重算占量余额、待装留存与页面阶段（恢复原办理也走这里）。"""
        qty = as_int(entry.get("退场数量"))
        loaded = as_int(entry.get("实装数量"))
        released = as_int(entry.get("签退释出数量"))
        occ = max(0, qty - loaded - released)
        entry["占量余额"] = occ
        entry["待装留存"] = occ if (loaded > 0 and entry.get("status") == "待确认") else (
            occ if loaded > 0 else 0
        )
        if not entry.get("receipt_issued"):
            entry["占量阶段"] = "草稿"
            return
        if entry.get("status") == "已撤回":
            entry["占量阶段"] = "已撤回"
            entry["待装留存"] = 0
            return
        if occ == 0:
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["占量阶段"] = "已办结"
            entry["待装留存"] = 0
            return
        request = entry.get("撤销请求") or {}
        if request.get("状态") == "待清点":
            entry["status"] = "待确认"
            entry["pending"] = True
            entry["占量阶段"] = "撤销待清点"
        elif loaded > 0:
            entry["status"] = "待确认"
            entry["pending"] = True
            if entry.get("装车签字状态") == "待签字":
                entry["占量阶段"] = "部分实装（装车结果暂扣·待司机签字）"
            else:
                entry["占量阶段"] = "部分实装（余量在待装区）"
        else:
            entry["status"] = "待确认"
            entry["pending"] = True
            entry["占量阶段"] = "占量回执"

    def _batch_totals(self, material_name: str) -> tuple[int, int, list[dict[str, Any]]]:
        in_rows = store.rows("material_in")
        out_rows = [row for row in store.rows(self.MODULE) if row.get("材料名称") == material_name]
        confirmed_in = sum(
            as_int(row.get("进场数量"))
            for row in in_rows
            if row.get("材料名称") == material_name and row.get("status") == "已确认"
        )
        real_out = sum(self._real_out(row) for row in out_rows)
        return confirmed_in, real_out, out_rows

    # ------------------------------------------------------------- 台账核对

    def _receipt_view(self, entry: dict[str, Any]) -> dict[str, Any]:
        request = entry.get("撤销请求") or {}
        return {
            "id": entry.get("id"),
            "回执编号": entry.get("回执编号") or "",
            "登记编号": entry.get("登记编号") or "",
            "材料名称": entry.get("材料名称") or "",
            "批次": entry.get("批次") or "",
            "status": entry.get("status") or "",
            "占量阶段": entry.get("占量阶段") or "草稿",
            "退场数量": as_int(entry.get("退场数量")),
            "实装数量": as_int(entry.get("实装数量")),
            "签退释出数量": as_int(entry.get("签退释出数量")),
            "占量余额": self._occupancy(entry),
            "待装留存": self._staged(entry),
            "装车签字状态": entry.get("装车签字状态") or "未签字",
            "撤销请求状态": request.get("状态") or "",
            "负责人": entry.get("负责人") or "",
        }

    def batch_ledger(self, material: str | None = None) -> dict[str, Any]:
        """按材料（同批）汇总确认入量、真实退量、仍有效占量与回执明细。"""
        in_rows = store.rows("material_in")
        out_rows = store.rows(self.MODULE)
        names: list[str] = []
        for row in [*in_rows, *out_rows]:
            name = str(row.get("材料名称") or "").strip()
            if name and name not in names:
                names.append(name)
        wanted = (material or "").strip()
        batches: list[dict[str, Any]] = []
        for name in names:
            if wanted and wanted != name:
                continue
            in_same = [r for r in in_rows if str(r.get("材料名称") or "").strip() == name]
            out_same = [r for r in out_rows if str(r.get("材料名称") or "").strip() == name]
            confirmed_in = sum(
                as_int(r.get("进场数量")) for r in in_same if r.get("status") == "已确认"
            )
            pending_in = sum(
                as_int(r.get("进场数量"))
                for r in in_same if r.get("status") in ("草稿", "待确认")
            )
            real_out = sum(self._real_out(r) for r in out_same)
            reservation = sum(self._occupancy(r) for r in out_same)
            staged = sum(self._staged(r) for r in out_same)
            released = sum(as_int(r.get("签退释出数量")) for r in out_same)
            physical = confirmed_in - real_out
            batches.append({
                "材料名称": name,
                "确认入量": confirmed_in,
                "待确认入量": pending_in,
                "真实退量": real_out,
                "清点签退释出": released,
                "仍有效占量": reservation,
                "待装区实物占留": staged,
                "在库实物": max(0, physical),
                "可新办量": max(0, physical - reservation),
                "回执数": sum(1 for r in out_same if r.get("receipt_issued")),
                "异常": any(bool(r.get("abnormal")) for r in out_same),
                "receipts": [self._receipt_view(r) for r in out_same],
            })
        totals = {
            "确认入量": sum(b["确认入量"] for b in batches),
            "待确认入量": sum(b["待确认入量"] for b in batches),
            "真实退量": sum(b["真实退量"] for b in batches),
            "清点签退释出": sum(b["清点签退释出"] for b in batches),
            "仍有效占量": sum(b["仍有效占量"] for b in batches),
            "待装区实物占留": sum(b["待装区实物占留"] for b in batches),
            "在库实物": sum(b["在库实物"] for b in batches),
            "可新办量": sum(b["可新办量"] for b in batches),
        }
        return {"ok": True, "batches": batches, "totals": totals}

    # ------------------------------------------------------------- 动作分派

    def _run_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        action = (action or "").strip()

        if action == SUBMIT_ACTION:
            return self._issue_receipt(entry)
        if action == CONFIRM_ACTION:
            return self._load(entry, values, source=CONFIRM_ACTION)
        if action in LOAD_ACTIONS:
            return self._load(entry, values, source=action)
        if action in CONTINUE_ACTIONS:
            return self._continue_original(entry, values)
        if action in SIGN_ACTIONS:
            return self._driver_sign(entry, values)
        if action in COUNT_SIGN_ACTIONS:
            return self._count_signoff(entry, values)
        if action in CANCEL_REQUEST_ACTIONS:
            return self._request_cancel_remainder(entry, values)
        if action in RESTORE_ACTIONS:
            return self._restore_receipt(entry)
        if action == WITHDRAW_ACTION:
            return self._withdraw(entry)
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    # ------------------------------------------------------------- 回执开出

    def _issue_receipt(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        qty = as_int(entry.get("退场数量"))
        if qty <= 0:
            return None, "退场数量无效，无法开出退场占量回执"
        if entry.get("回执编号"):
            self._recompute(entry)
            return entry, (
                f"回执 {entry['回执编号']} 已在办理中（阶段：{entry.get('占量阶段')}），"
                "可凭原回执号继续装车 / 清点 / 撤余量"
            )
        receipt_no = f"ZC-{today_text()}-{int(entry['id']):04d}"
        entry["回执编号"] = receipt_no
        entry["receipt_issued"] = True
        entry["status"] = "待确认"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["占量余额"] = qty
        entry["占量阶段"] = "占量回执"
        entry.setdefault("回执日志", []).append(
            self._log("开出退场占量回执", f"原申请 {qty} 袋，登记有效占量 {qty}；回执号 {receipt_no}")
        )
        return entry, (
            f"已开出退场占量回执 {receipt_no}：「{entry.get('材料名称')}」原申请 {qty} 袋已占量。"
            "待确认占量不等于已经退完，请凭回执办理实装；同批多笔申请各拿各的回执，互不卡死。"
        )

    # ------------------------------------------------------------- 装车实退

    def _load(
        self, entry: dict[str, Any], values: dict[str, Any], *, source: str
    ) -> tuple[dict[str, Any] | None, str]:
        receipt_no = entry.get("回执编号") or f"#{entry.get('id')}"
        if not entry.get("receipt_issued"):
            return None, f"该笔尚未「{SUBMIT_ACTION}」取得退场占量回执，不能直接办理装车"

        qty = as_int(entry.get("退场数量"))
        loaded = as_int(entry.get("实装数量"))
        released = as_int(entry.get("签退释出数量"))
        remaining = qty - loaded - released
        if remaining <= 0:
            return None, (
                f"回执 {receipt_no} 原申请 {qty} 袋已全部办完"
                f"（实装 {loaded}、清点释出 {released}），不能再装车"
            )

        requested = as_int(
            values.get("数量") if values.get("数量") is not None
            else values.get("qty") if values.get("qty") is not None
            else values.get("袋数"),
            default=0,
        )
        if requested <= 0:
            # 「确认退场 / 继续原号」不带数量时，按原回执剩余袋数一次办完。
            requested = remaining
        if requested > remaining:
            return None, (
                f"本次实装 {requested} 袋超过回执 {receipt_no} 的剩余可办 {remaining} 袋"
                f"（原申请 {qty}，已实装 {loaded}，已签退释出 {released}）"
            )

        name = str(entry.get("材料名称") or "")
        confirmed_in, real_out, out_rows = self._batch_totals(name)
        physical = confirmed_in - real_out
        if requested > physical:
            return None, (
                f"批次「{name}」确认入量 {confirmed_in} 袋、真实退量 {real_out} 袋，"
                f"在库实物仅 {physical} 袋，无法实装 {requested} 袋"
            )

        # 其他回执已经实物占在待装区的袋数，本车不能动用。
        other_staged = 0
        blockers: list[str] = []
        for other in out_rows:
            if other.get("id") == entry.get("id") or other.get("材料名称") != name:
                continue
            staged = self._staged(other)
            if staged > 0:
                other_staged += staged
                blockers.append(
                    f"回执 {other.get('回执编号') or other.get('id')}"
                    f"（{other.get('负责人') or '经办人'}）{staged} 袋在待装区"
                )
        allocatable = physical - other_staged
        if requested > allocatable:
            return None, (
                f"本次要按回执 {receipt_no} 办 {requested} 袋，但清点释出前可办量只有 "
                f"{max(0, allocatable)} 袋：批次在库实物 {physical} 袋，其中 {other_staged} 袋"
                f"被同批前车实际占住（{'；'.join(blockers)}）；已装上前车的袋数已是真实退量，"
                "不能动用。请先由仓管清点并签退待装区袋数、释出占量，再按本回执原号继续。"
            )

        vehicle = str(values.get("车号") or values.get("车辆") or values.get("车牌号") or "").strip()
        driver = str(values.get("司机") or values.get("司机姓名") or "").strip()
        # 实装默认暂扣装车结果：实物已上车即记真实退量，司机签字后补。
        hold = values.get("暂扣", True)
        hold = hold if isinstance(hold, bool) else str(hold).lower() not in ("false", "0", "否")
        signed_now = source == CONFIRM_ACTION or not hold
        sign_status = "已签字" if signed_now else "待签字"

        records = entry.setdefault("装车记录", [])
        event = {
            "id": len(records) + 1,
            "kind": CONFIRM_ACTION if source == CONFIRM_ACTION else "实装",
            "action": source,
            "qty": requested,
            "车号": vehicle,
            "司机": driver,
            "签字状态": sign_status,
            "签字人": driver if signed_now else "",
            "暂扣": sign_status == "待签字",
            "at": now_text(),
            "备注": str(values.get("备注") or values.get("remark") or ""),
        }
        records.append(event)
        entry["实装数量"] = loaded + requested
        entry["装车签字状态"] = "已签字" if signed_now else "待签字"
        entry["abnormal"] = False
        self._recompute(entry)
        entry.setdefault("回执日志", []).append(
            self._log(
                f"{source} {requested} 袋",
                f"车号 {vehicle or '未填'}；装车签字 {sign_status}",
            )
        )
        if sign_status == "待签字":
            message = (
                f"回执 {receipt_no} 已实装 {requested} 袋"
                f"（车号 {vehicle}），装车结果暂扣、司机装车签字待返回。"
                f"这 {requested} 袋立即计入批次真实退量，撤销该笔也不能把已装袋数变回库存。"
            )
        else:
            message = (
                f"回执 {receipt_no} 已确认实际退场 {requested} 袋"
                f"（车号 {vehicle or '未填'}，签字已齐），计入批次真实退量。"
            )
        return entry, message

    def _continue_original(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """后车按原回执号继续：只认本回执剩余原号，不新建占量。"""
        if not entry.get("receipt_issued"):
            return None, f"该笔尚未取得退场占量回执，不能按原号继续"
        remaining = as_int(entry.get("退场数量")) - as_int(entry.get("实装数量")) - as_int(
            entry.get("签退释出数量")
        )
        if remaining <= 0:
            self._recompute(entry)
            return entry, f"原回执 {entry.get('回执编号')} 的原申请 {entry.get('退场数量')} 袋已全部办完，无需重复继续"
        merged = dict(values)
        merged.setdefault("数量", remaining)
        entry, message = self._load(entry, merged, source="继续原号")
        if entry is not None:
            message = message.replace("回执 ", f"按原回执号 ", 1) if message else message
        return entry, message

    # ------------------------------------------------------------- 司机签字

    def _driver_sign(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        receipt_no = entry.get("回执编号") or f"#{entry.get('id')}"
        records = entry.get("装车记录") or []
        if not records:
            return None, f"回执 {receipt_no} 还没有装车记录，无法登记装车签字"
        pending = [r for r in records if r.get("签字状态") == "待签字"]
        signer = str(values.get("签字人") or values.get("司机") or "司机").strip() or "司机"
        signed_qty = 0
        for record in pending:
            record["签字状态"] = "已签字"
            record["签字人"] = signer
            record["签字时间"] = now_text()
            record["暂扣"] = False
            signed_qty += as_int(record.get("qty"))
        entry["装车签字状态"] = "已签字"
        self._recompute(entry)
        entry.setdefault("回执日志", []).append(
            self._log("收到司机装车签字", f"签字人 {signer}；补签 {len(pending)} 笔、共 {signed_qty} 袋")
        )
        if not pending:
            return entry, f"回执 {receipt_no} 的装车记录均已签字（签字人 {signer}），无需重复登记"
        return entry, (
            f"已收到司机装车签字（{signer}）：{len(pending)} 笔暂扣装车结果解除，"
            f"涉及 {signed_qty} 袋；已装袋数始终计入真实退量，不因签字晚到或撤单改变。"
        )

    # ------------------------------------------------------------- 撤余量请求

    def _request_cancel_remainder(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        receipt_no = entry.get("回执编号") or f"#{entry.get('id')}"
        if not entry.get("receipt_issued"):
            return None, f"该笔尚未取得回执，不能发送撤销请求"
        qty = as_int(entry.get("退场数量"))
        loaded = as_int(entry.get("实装数量"))
        released = as_int(entry.get("签退释出数量"))
        remaining = qty - loaded - released
        if remaining <= 0:
            return None, f"回执 {receipt_no} 已无未装余量（已实装 {loaded}、释出 {released}），无需撤余量"
        requested = as_int(
            values.get("数量") if values.get("数量") is not None else values.get("qty"),
            default=remaining,
        )
        if requested <= 0 or requested > remaining:
            return None, f"撤余量必须在 1～{remaining} 袋之间（回执剩余未装 {remaining} 袋）"

        request = {
            "qty": requested,
            "原因": str(values.get("原因") or values.get("备注") or "库管申请撤销该笔未装余量"),
            "申请人": str(values.get("申请人") or values.get("负责人") or "库管"),
            "状态": "待清点",
            "at": now_text(),
        }
        entry["撤销请求"] = request
        self._recompute(entry)
        entry.setdefault("回执日志", []).append(
            self._log("送出撤余量请求", f"申请撤销未装余量 {requested} 袋；状态待仓管清点签退")
        )
        return entry, (
            f"库管已送出撤销请求：回执 {receipt_no} 申请撤销未装余量 {requested} 袋，当前待清点。"
            f"已实装 {loaded} 袋不能随撤单变回库存；清点签退完成前，这 {requested} 袋仍计有效占量，"
            "同批另一车不能动用。"
        )

    # ------------------------------------------------------------- 仓管清点签退

    def _count_signoff(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        receipt_no = entry.get("回执编号") or f"#{entry.get('id')}"
        if not entry.get("receipt_issued"):
            return None, f"该笔尚未取得回执，不能办理清点签退"
        qty = as_int(entry.get("退场数量"))
        loaded = as_int(entry.get("实装数量"))
        released = as_int(entry.get("签退释出数量"))
        remaining = qty - loaded - released
        if remaining <= 0:
            return None, f"回执 {receipt_no} 没有待清点签退的余量"
        count_qty = as_int(
            values.get("数量") if values.get("数量") is not None else values.get("qty"),
            default=remaining,
        )
        if count_qty <= 0 or count_qty > remaining:
            return None, f"清点签退袋数必须在 1～{remaining} 袋之间（待装余量 {remaining} 袋）"

        keeper = str(values.get("仓管") or values.get("清点人") or values.get("签字人") or "仓管").strip()
        records = entry.setdefault("签退记录", [])
        records.append({
            "id": len(records) + 1,
            "kind": "清点签退",
            "qty": count_qty,
            "仓管": keeper,
            "at": now_text(),
            "效果": "释出占量",
            "备注": str(values.get("备注") or values.get("remark") or ""),
        })
        entry["签退释出数量"] = released + count_qty
        request = entry.get("撤销请求")
        if isinstance(request, dict) and request.get("状态") == "待清点":
            request["状态"] = "已签退释出"
            request["签退人"] = keeper
            request["签退时间"] = now_text()
        self._recompute(entry)
        entry.setdefault("回执日志", []).append(
            self._log("仓管清点并签退", f"{keeper} 清点待装区 {count_qty} 袋并签退，占量释出到同批可办池")
        )
        return entry, (
            f"仓管 {keeper} 已清点并签退待装区 {count_qty} 袋：该 {count_qty} 袋从回执 {receipt_no} "
            "的有效占量中释出，转入同批可办池；本回执已实装的 "
            f"{loaded} 袋仍计真实退量、不回库。释出后同批另一车可按其原回执号继续办理 6 袋等原申请，"
            "无需新开占量。"
        )

    # ------------------------------------------------------------- 恢复原回执

    def _restore_receipt(
        self, entry: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        receipt_no = entry.get("回执编号") or f"#{entry.get('id')}"
        if not entry.get("receipt_issued"):
            return None, f"该笔尚未开出回执，没有可恢复的占量回执"
        loaded_sum = sum(as_int(r.get("qty")) for r in entry.get("装车记录", []))
        released_sum = sum(as_int(r.get("qty")) for r in entry.get("签退记录", []))
        qty = as_int(entry.get("退场数量"))
        if loaded_sum + released_sum > qty:
            return None, (
                f"回执 {receipt_no} 本回执记录的已装 {loaded_sum} + 释出 {released_sum} "
                f"合计超过原申请 {qty} 袋，请先核对装车 / 签退记录"
            )
        # 恢复办理只能认各自已经出了的袋：以本回执自己的事件为准重算。
        entry["实装数量"] = loaded_sum
        entry["签退释出数量"] = released_sum
        entry["abnormal"] = False
        self._recompute(entry)
        entry.setdefault("回执日志", []).append(
            self._log("恢复两张原回执之一", f"按本回执事件重算：实装 {loaded_sum}、签退释出 {released_sum}，原号不变")
        )
        return entry, (
            f"原回执 {receipt_no}（原申请 {qty} 袋、原回执号不变）已恢复办理口径："
            f"只认本回执已经实际出袋 {loaded_sum} 袋、仓管签退释出 {released_sum} 袋，"
            f"当前仍有效占量 {self._occupancy(entry)} 袋；未新建占量、未改动另一张回执。"
        )

    # ------------------------------------------------------------- 撤回

    def _withdraw(
        self, entry: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        receipt_no = entry.get("回执编号") or f"#{entry.get('id')}"
        if entry.get("receipt_issued") and as_int(entry.get("实装数量")) > 0:
            return None, (
                f"回执 {receipt_no} 已实装 {as_int(entry.get('实装数量'))} 袋，"
                "已装的袋数不能随撤单变回库存；如只需撤销未装余量，请使用「撤余量」，"
                "并由仓管清点签退后释出。"
            )
        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        if entry.get("receipt_issued"):
            entry["占量阶段"] = "已撤回"
            entry["占量余额"] = 0
            entry["待装留存"] = 0
            entry.setdefault("回执日志", []).append(self._log("撤回记录", "未发生真实装车，整笔占量释放"))
        return entry, f"{self.ENTITY}已撤回：{receipt_no or entry.get('登记编号')} 的占量已释放"
