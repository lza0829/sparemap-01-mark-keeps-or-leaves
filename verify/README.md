# `verify/` — 「标坏当下物4不写」一致性修复的可重跑验证台

本目录是备块楔应用（`/workspace/backend` + `/workspace/frontend`）这次缺陷修复的**独立验证台**：

- `run_assertions.py`：62 项纯接口/库内断言，自动拉起真实 uvicorn 子进程（独立临时 SQLite），覆盖四段场景 + 重启持久 + 旧库启动对账 + 先红后绿对拍；
- `shoot_ui.py`：四段真实浏览器（Playwright + Chromium）按固定页序点击对拍并产出 PNG 截图与 manifest；
- `serve_web.py`：把 `frontend/dist` 静态产物与 `/api/*` 反代到后端，复刻 docker-compose 的 nginx+api 拓扑；
- `setup_browser_libs.sh`：无 root 最小容器里，从 Debian 官方源（tuna 镜像）下载解压 Chromium 156 与全部运行库/中文字体到 `.sysroot/`；
- `oldroot/backend`：用 `git archive HEAD backend` 导出的**修复前 pristine 后端**，用于 RED 对拍；
- `fixtures/标坏当下物4不写.md`：纸面夹具单独归档；
- `截图口径.md`：每张截图必须可核的事实清单；
- `evidence/`：红/绿日志、机读报告、各段 JSON 快照、截图 `shots/`、服务器日志。

## 1. 选定的听法（唯一语义）

**听标坏当下（eager at mark-bad）**：坏块页 `POST /api/坏块/标记` 把物N 标已坏的**同一事务**内，所有对齐挂在物N 上的逻辑行立即改指最小空闲备块（`align=对齐`、`generation+1`、旧字节携到备块、留迁迹与核读投影）。标完**不做任何写入**，坏块列表 / 映射 / 盘面同一刷新窗即一致指向「离开」。

明确不采用「听下次写入」的闪切槽方案；写路径上的坏块迁移仅保留为安全网（任何回执都不得落已坏块、读出不得把坏块旧字节当有效数据）。实现核心：`backend/app/services/remap.py` 的 `mark_bad` / `_eager_move_map_off_bad` / `reconcile_bad_maps`，事务回滚缝由水位 `标坏半1`（别名 `mark_bad_half_1`，请求体 `fault` 或环境 `SPAREMAP_FAULT`）触发。

## 2. 环境与一次性准备

容器为 Debian 12 minimal，uid=1000、无 sudo、系统缺 Chromium 全部共享库。验证 venv 已建在 `/workspace/verify/.venv`（Python 3.11，含 fastapi 0.115.5 / uvicorn 0.32.1 / pydantic 2.14.4 / playwright 1.65.3）。重建：

```bash
python3 -m venv /workspace/verify/.venv
/workspace/verify/.venv/bin/pip install -i https://pypi.tuna.tsinghua.edu.cn/simple \
    -r /workspace/backend/requirements.txt playwright
# 前端构建（node 可用时；dist 已随本次工作构建好）
cd /workspace/frontend && npm install --cache /workspace/verify/.npm-cache && npm run build
```

浏览器截图工具链（用户态 sysroot，不动系统）：

```bash
bash /workspace/verify/setup_browser_libs.sh
# 产物：verify/.sysroot/（Chromium 156 + 库 + 文泉驿字体）、verify/.chrome-bin（真实 chrome 路径指针）、
#       verify/fonts.conf、evidence/browser-setup-v2.log、evidence/apt-download-failures.log
```

> 说明：Playwright 1.65.3 自带的 Chromium 1255 构建在本环境出口被微软 CDN 网关拒为 400、国内镜像无该修订；故改用 Debian bookworm-security 官方签名的 Chromium 156（与 159 仅差三个小版本，所用 CDP 能力完全兼容），由 `shoot_ui.py` 的 `executable_path` 驱动。库通过 `LD_LIBRARY_PATH=.sysroot/...` 注入，中文字体通过 `FONTCONFIG_FILE=verify/fonts.conf` 注入。

## 3. 跑 API 断言（权威功能证据）

```bash
cd /workspace
# 全量 62 项（5 个组，自动启停 5 个 uvicorn，端口 12741-12745）
/workspace/verify/.venv/bin/python verify/run_assertions.py 2>&1 | tee verify/evidence/run-latest.log
echo "SUITE_EXIT=$?"

# 只跑某一组：seg1 | seg2 | seg3 | seg4 | legacy
/workspace/verify/.venv/bin/python verify/run_assertions.py --group seg3
```

端口/库/故障对应：

| 组 | 端口 | 库 | 故障注入 | 覆盖 |
|---|---|---|---|---|
| seg1 | 12741 | `runtime/g1.db` | — | 段一标完只刷 + 重启持久 + 同进程水位小测 |
| seg2 | 12742 | `runtime/g2.db` | — | 段二写入「标坏甲」全链 |
| seg3 | 12743 | `runtime/g3.db` | `SPAREMAP_FAULT=标坏半1` | 段三半截回退（含库内直查） |
| seg4 | 12744 | `runtime/g4.db` | — | 段四副卡旁读/连标/物5 同听法 |
| legacy | 12745 | `runtime/g5-legacy.db`（脚本预造旧库，不 wipe） | — | 旧库启动对账 + 二次启动幂等 |

结果产物：`evidence/assert-report.json`（机读逐条）、`evidence/assert-log.txt`、`evidence/seg1-three-views.json`、`seg2-write-evidence.json`、`seg3-rollback.json`、`seg4-subcard-sideread.json`、`seg5-legacy.json`、`server-g*.log`。

### 先红（证明断言确实咬住旧缝）

```bash
# 导出修复前 HEAD 的后端到 verify/oldroot/backend（已导出；如需重建）
rm -rf /workspace/verify/oldroot && mkdir -p /workspace/verify/oldroot
git -C /workspace archive HEAD backend | tar -x -C /workspace/verify/oldroot

SPAREMAP_VERIFY_BACKEND=/workspace/verify/oldroot/backend \
  /workspace/verify/.venv/bin/python /workspace/verify/run_assertions.py \
  2>&1 | tee /workspace/verify/evidence/red-before-fix.log
# 预期：合计 62 项 PASS 24 / FAIL 38，退出码 1
```

本次留存的红/绿对照：`evidence/red-before-fix.log`（24/38）与 `evidence/green-after-fix.log`（62/62）。

## 4. 跑四段浏览器截图（UI 可核证据）

```bash
cd /workspace
# 推荐：包装脚本已固化 LD_LIBRARY_PATH / FONTCONFIG_FILE / python -u
bash verify/run_shoot.sh 2>&1 | tee verify/evidence/shoot-run.log

# 或手动注入等价环境：
export LD_LIBRARY_PATH=/workspace/verify/.sysroot/usr/lib/x86_64-linux-gnu:\
/workspace/verify/.sysroot/lib/x86_64-linux-gnu:/workspace/verify/.sysroot/usr/lib:\
/workspace/verify/.sysroot/lib:/workspace/verify/.sysroot/usr/lib/x86_64-linux-gnu/pulseaudio
export FONTCONFIG_FILE=/workspace/verify/fonts.conf
# CHROME_BIN 可不设：shoot_ui 会读 verify/.chrome-bin 指针
/workspace/verify/.venv/bin/python -u verify/shoot_ui.py 2>&1 | tee verify/evidence/shoot-run.log
echo "SHOOT_EXIT=$?"
```

脚本自管 3 个后端（12761 段一+段二共用同一库、12762 故障段三、12763 段四）与 3 个静态代理（7801/7802/7803），结束自动清理。产物：`evidence/shots/seg1-01..04*`、`seg2-01..06*`、`seg3-01..03*`、`seg4-00..06*`（PNG + 同名 `.txt`）、`manifest.json`（含每段浏览器侧机判与 failures）、`seg3-pre.json`、`seg3-rollback.json`、`seg4-subcard-sideread.json`。任一浏览器侧对拍失败退出码为 1 并留下 `segN-ERROR.png`。

人工单看拓扑也可手动起：

```bash
SPAREMAP_DB=/workspace/verify/runtime/manual.db \
  /workspace/verify/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 12700 \
  --app-dir /workspace/backend &
/workspace/verify/.venv/bin/python /workspace/verify/serve_web.py \
  --port 7700 --api http://127.0.0.1:12700 --dist /workspace/frontend/dist
# 浏览器开 http://127.0.0.1:7700/bad ；页序固定 坏块(/bad) → 映射(/map) → 盘面(/) → 读写(/io) → 迁迹(/trail) → 核读(/verify)
```

## 5. 断言设计要点（为什么可信）

1. **只认外部事实**：HTTP 状态/响应体 + 直接只读 SQLite 快照（`db_all`），不 import 被测后端代码做断言（除启动子进程外）；旧码红跑通过 `SPAREMAP_VERIFY_BACKEND` 指向 pristine 导出目录，与工作树修复物理隔离。
2. **真实进程与重启**：每组独立 uvicorn + 独立 DB 文件；段一/段五包含 `stop()` 后以 `wipe=False` 重新 `start()`，验证映射与坏块列表持久、对账幂等。
3. **事务回滚可证**：水位在迁移函数内部、映射 UPDATE 之前/之间抛 `HTTPException`，`app.db.db()` 上下文回滚整拍；段三额外直查 `blocks.kind` 与 `trail` 计数，禁止「列表已含 4 而映射半改」。
4. **多介质隔离**：所有读接口支持 `media_id`；段四对副卡做标前/标后全量 JSON 与库内 `blocks/map_rows` 快照逐行比对。
5. **精确落点编码**：种子物12 被逻2 占用且 `pick=最小空闲号`，故主卡标物4→物13、再标物5→物14 是确定值，断言与截图 testid 都按此编码；同时断言逻2 行（物12/第2代）不被任何标坏路径改写。
6. **前端钩子不改变业务**：仅新增 `data-testid` 与提示条，路由与导航顺序保持原样；页序由 `shoot_ui.py` 的访问顺序强制（坏块→映射→盘面→读写→迁迹→核读），Rules 页未被用作标坏入口。

## 6. 目录与产物索引

```
verify/
├── run_assertions.py          # 62 项断言套件（Server/http/Report + 五组场景）
├── shoot_ui.py                # 四段 Playwright 截图对拍
├── serve_web.py               # dist 静态 + /api 反代（等价 nginx 拓扑）
├── setup_browser_libs.sh      # 用户态 Chromium sysroot + 中文字体准备
├── fonts.conf                 # 指向 .sysroot 字体目录的 fontconfig 配置
├── .chrome-bin                # 指向 .sysroot 内 chromium 真实二进制
├── 截图口径.md                 # 每张截图的可核判据
├── README.md                  # 本文件
├── fixtures/标坏当下物4不写.md  # 纸面夹具单独归档
├── oldroot/backend/           # HEAD 修复前后端导出（RED 对拍）
├── .venv/                     # 验证用 Python 环境（不入库）
├── .sysroot/ debs/ apt/       # 用户态浏览器库/ deb 包/本地 apt 状态（不入库）
├── runtime/                   # 各组临时 DB 与 WAL
└── evidence/
    ├── red-before-fix.log     # 先红：24 PASS / 38 FAIL（旧码）
    ├── green-after-fix.log    # 后绿：62 PASS / 0 FAIL（修复码）
    ├── assert-report.json     # 逐条机读结果
    ├── assert-log.txt         # 最近一次全量文本
    ├── seg1..seg5-*.json      # 各段接口证据快照
    ├── browser-setup-v2.log   # 浏览器工具链安装日志
    ├── apt-download-failures.log
    ├── server-g*.log / web-*.log / shoot-run.log
    ├── REPORT.md              # 验收总报告
    └── shots/                 # 四段 PNG + 同名 txt + manifest.json
```

## 7. 复现结果一览（本次运行）

| 验证层 | 命令 | 结果 |
|---|---|---|
| 旧码 RED | `SPAREMAP_VERIFY_BACKEND=verify/oldroot/backend python verify/run_assertions.py` | **PASS 24 / FAIL 38**，exit 1（缝被抓住） |
| 修复 GREEN | `python verify/run_assertions.py` | **PASS 62 / FAIL 0**，exit 0 |
| 前端构建 | `npm run build`（frontend） | 成功，dist 含全部 testid |
| 四段浏览器截图 | `bash verify/run_shoot.sh`（2026-12-02 实跑） | **退出码 0；20 张 PNG；`shots/manifest.json` failures=0**，四段机判全过 |
