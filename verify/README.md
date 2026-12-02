# 余料退场占量回执修复 —— 验收材料

本目录保存本次「同批 10 袋、两笔退场 7/6 冲突」修复的复现与验收脚本、日志和浏览器截图。
应用代码本身只改动了 `backend/app/services/material_out.py`、`backend/app/services/base.py`、
`backend/app/schemas.py`、`backend/app/routers/resource.py` 与前端
`frontend/src/data/types.ts`、`frontend/src/data/modules.ts`、
`frontend/src/api/backend-service.ts`、`frontend/src/views/WorkbenchView.vue`，
并新增 `frontend/src/components/BatchLedgerPanel.vue`。

## 业务口径（两处页面共同核对）

同一批材料（按「材料名称」归批，`批次` 字段作展示标签）维护三个量：

| 量 | 含义 |
| --- | --- |
| 确认入量 | `material_in` 中该批 `status=已确认` 的进场数量合计（10 + 补入 1 = 11） |
| 真实退量 | 退场回执上**已经实际装车 / 确认退场**的袋数；装车结果可暂扣、司机签字可晚到，上车即记账；已装袋数不随撤单回库（5 + 6 = 11） |
| 仍有效占量 | 回执原申请数中未转真实退量、也未被仓管清点签退释出的余额（冲突点 8：前车余 2 + 后车原 6；终态 0） |

关键规则：

1. 「提交确认」对每笔申请开出**退场占量回执**（回执号 `ZC-YYYYMMDD-序号`），两笔各拿各的回执，
   待确认占量不再把可办原单卡死。
2. 「实装装车」按回执办理真实装车（可填袋数 / 车号），默认**暂扣装车结果**等待司机签字；
   数量立即计入真实退量。
3. 「撤余量」只登记撤销请求（`待清点`），不立即释放占量；清点签退前，已开始装车回执的未装余量
   视为留在待装区的实物占留，其他车办理时会被拦截（冲突点后车 6 袋只能办 4 袋）。
4. 「清点签退」由仓管清点待装区袋数并签退，把对应袋数从原回执占量**释出到同批可办池**
   （本剧本 2 袋释出后并入后车原号 6 袋的实装，不重复计退）。
5. 「装车签字」补登司机签字，不改数量。
6. 后车「继续原号」始终用**同一张原回执**办完剩余原申请，不新建占量；
   「恢复回执」按本回执自己的装车 / 签退记录重算，只认各自已经出了的袋。

## 一键复现

```bash
# 1) 基线：修复前代码副本上复现 7、6 两笔确认退场都报错（需要 backend/.venv 依赖）
./run_baseline.sh

# 2) 修复后 API 全剧本（自动起 8012 后端、临时库，40 项断言）
./run_api_acceptance.sh

# 3) 修复后真实浏览器 UI 全剧本（自动起 8013 后端 + 5174 Vite，24 项断言 + 截图）
./run_ui_acceptance.sh
```

也可以手动：

```bash
# 后端（修复后）
cd /workspace/backend && WORKBENCH_DB=/tmp/wb.sqlite3 .venv/bin/uvicorn app.main:app --port 8012
python3 /workspace/verify/scripts/acceptance_scenario.py http://127.0.0.1:8012

# 前端（另一个终端）
cd /workspace/frontend && VITE_PROXY_TARGET=http://127.0.0.1:8012 npm run dev -- --port 5173
```

## 目录与产物

- `baseline_snapshot/`：修复前三个后端文件的原样备份。
- `baseline_backend/`：可直接运行的**修复前**后端完整副本（用于基线复现）。
- `scripts/repro_baseline.py`：基线步骤脚本（10 袋进场 → 7/6 登记 → 都提交确认 → 都确认退场报错）。
- `baseline_repro.log` / `baseline_repro_repeat.log`：基线复现输出，
  典型报错 `退场量 7 超过可用量 4`、`退场量 6 超过可用量 3`，待确认占量残留 13。
- `scripts/acceptance_scenario.py`：修复后端到端剧本，40 项检查全部 PASS
  （见 `acceptance_run.log`），含并发提交「撤余量 + 后车继续」、未清点拦截、
  清点签退 + 签字后后车原号 6 袋、终态 11/11/0、无新占量、恢复两张原回执、两页面列表独立汇总一致。
- `scripts/ui_playwright.mjs`：Playwright + Chromium 真实浏览器驱动，24 项检查全部 PASS
  （见 `ui_playwright_final.log`），覆盖弹窗默认数量、填写提交、页脚拦截、台账面板实时刷新、
  两个页面同一口径、控制台与 404 检查。
- `screenshots/`：浏览器关键节点截图（`01` 进场 10、`02` 两张回执、`03` 前车实装 5 暂扣、
  `04` 补入 1、`05` 未清点后车被拦、`06` 退场页终态、`07` 材料进场页同批核对）。
- `ui-smoke/`：本目录内独立安装的 playwright / jsdom（仅测试基础设施，不属于应用）。
- `chrome-libs/`：容器内无 root 安装 Chromium 系统依赖时，从 Debian 源下载解包的
  `.deb` 库与说明；运行 Playwright 时用
  `LD_LIBRARY_PATH=/workspace/verify/chrome-libs/root/usr/lib/aarch64-linux-gnu:/workspace/verify/chrome-libs/root/lib/aarch64-linux-gnu`。
  另已把文泉驿正黑字体放到 `~/.local/share/fonts` 以便截图显示中文。
- `scripts/ui_smoke.mjs`：早期 jsdom + Vite SSR 挂载尝试（受双 Vue 运行时限制，
  最终以 Playwright 为准，保留备查）。
