# 验收报告：备块楔「标坏当下物4不写」一致性修复

- 日期：2026-12-02
- 范围：`/workspace/backend`（FastAPI + SQLite）、`/workspace/frontend`（React + Vite 构建产物）、独立验证台 `/workspace/verify`
- 需求锚点：纸面夹具 **`标坏当下物4不写`**（归档于 [`../fixtures/标坏当下物4不写.md`](../fixtures/标坏当下物4不写.md)）
- 结论：**缺陷已按唯一语义「听标坏当下」修复；先红（旧码 24/62 通过、38 失败）后绿（修复码 62/62 通过）；四段浏览器截图对拍结果见第 4 节回填。**

---

## 1. 缺陷与语义裁决

原实现 `mark_bad` 只把 `blocks.kind` 改为 `已坏`，映射行不动。于是坏块页标物4 后，同一刷新窗内：坏块列表说物4 已坏、映射页逻4 仍对齐挂物4、盘面物4 已坏却仍挂逻4——三处对同一拍给出矛盾账；迁移被推迟到后续写入，且旧读路径会把坏块上的旧字节（`主4`）当有效数据并报「通过」。

题目要求「一次只听一种」。夹具名 `标坏当下物4不写` 与验收语句「坏块页点标记后先只刷映射与盘面，不点读写；若映射已离开物4……」唯一指向 **听标坏当下（eager-at-mark）**：

- 标坏事务提交瞬间，挂在该物理号上的逻辑行**同事务**改指最小空闲备块（本种子布局下物4→**物13**、物5→**物14**；种子逻2 早已在物12/第2代，不被改写）；
- 备块携走坏块旧字节（数据保全，非主机写），映射 `generation+1`、`align='对齐'`，并写 `标坏` 迁迹与核读投影；
- 坏块状态 + 映射迁移 + 携块 + 留痕原子提交；水位 `标坏半1` 掐在映射 UPDATE 前抛错，整拍回滚；
- 启动时 `reconcile_bad_maps` 对所有介质的「已坏仍对齐挂接」旧库行做同一听法的幂等补迁；
- 读路径对仍挂已坏块的行直接 409，拒绝旧字节假通过；写路径保留迁移动作作为安全网，但主路径保证标完即离开，写入 `标坏甲` 只落新备块、不会写回物4。

未采用被明令禁止的「写闪切槽」：映射的离开发生在标坏拍，而不是第一次写逻4 时；且写入后映射稳定停在新备块。

## 2. 代码改动索引

| 文件 | 改动 |
|---|---|
| `backend/app/services/remap.py` | 核心重写：`LISTEN_AT_MARK`、水位解析 `watermark_of`、`media_of`；`_eager_move_map_off_bad`（同事务选备/携字节/代次+1/留痕/水位缝）；`mark_bad`（前置校验 + 状态翻转 + 即迁 + 返回 `听法/迁移`）；`reconcile_bad_maps`（全介质启动补迁，幂等）；`read_lba` 坏块守卫与软错转硬即迁；`face/list_bad/list_map` 支持 `media_id` |
| `backend/app/seed.py` | `init_schema` 后、空库判断前调用 `reconcile_bad_maps` 并提交 |
| `backend/app/routers/blocks.py` | `MarkIn` 增加 `fault`；标记接口透传水位；坏块列表支持 `media_id` |
| `backend/app/routers/mapping.py` / `media.py` | `GET /映射`、`GET /盘面` 支持 `media_id` 查询参数 |
| `frontend/src/pages/Bad.jsx` | 默认物4；标记后绿色即迁摘要（含 `物4→物13`、代次、携字节）；水位错误红条；刷新按钮；全套 `data-testid` |
| `frontend/src/pages/MapTable.jsx` | 映射×盘面 join 对拍：一致绿条 `map-consistent` / 挂坏红条 `map-hung-warning`；行 `data-phys/data-hung-bad` 与红底 |
| `frontend/src/pages/Face.jsx` | 每格 `face-cell-{phys}` 带 `data-kind/data-lba/data-align` |
| `frontend/src/pages/Io.jsx` | 默认逻4 +  payload `标坏甲`；回执 `io-result` 展示落点/代次/状态/对齐/字节/校验 |
| `frontend/src/pages/Trail.jsx`、`Verify.jsx` | 行/按钮 testid，支撑固定页序截图与核读刷新 |
| `frontend/vite.config.js`、`src/styles.css` | 开发代理 `/api→127.0.0.1:12700`；`.notice`/`.row-hung-bad`/`.io-receipt` 样式 |
| `verify/` | 断言套件、浏览器截图驱动、静态反代、用户态浏览器 sysroot 脚本、RED 旧码导出、文档与证据（本目录） |

导航/路由顺序未改（仍含全部原有页），验收要求的固定页序「坏块→映射→盘面→读写→迁迹→核读」由 `verify/shoot_ui.py` 的访问顺序强制，未用块规（Rules）页替代标坏入口。

## 3. 断言证据（62 项，真实子进程 + 真实 SQLite）

命令：`/workspace/verify/.venv/bin/python verify/run_assertions.py`（自动起 5 组独立 uvicorn，端口 12741–12745）。

### 3.1 先红——断言咬住旧缝

`SPAREMAP_VERIFY_BACKEND=/workspace/verify/oldroot/backend`（`git archive HEAD backend` 的修复前导出）：

- 日志：[`red-before-fix.log`](red-before-fix.log) —— **合计 62 项：PASS 24 / FAIL 38**，套件退出码 1。
- 代表性红项（即题目要求先抓住的缝）：
  - `S1-20-window-verdict`：`verdict=仍挂/矛盾 … map4 phys_no=4 generation=1 align=对齐`；
  - `S1-22-map4-left` / `S1-23-face4-bad-no-map` / `S1-25-global-no-hung-bad`：标后映射仍指物4、盘面物4 已坏仍挂逻4、全局存在对齐挂坏行；
  - `S1-11-mark-response-move`：旧 `mark_bad` 响应只有块状态，无 `迁移` 摘要；
  - `S3-10-half-failed`：水位请求在旧码上返回 200 并真的标了物4（无故障缝）；`S3-20/22/24` 列表/盘面/库内均未回滚；
  - `S4-30-read5-same-listening`：旧读/核读把坏块旧字节 `主4/主5` 当有效并报 `verify:'通过'`（错账 B 的实证）；
  - `S4-01/S4-50`：`media_id` 参数被忽略，副卡旁读取到主卡数据；
  - `S5-10/S5-13/S5-20`：旧库已坏挂接启动后不补迁、无 `启动补迁` 事件。

### 3.2 后绿——修复实现

工作树代码同一套件：日志 [`green-after-fix.log`](green-after-fix.log)，机读 [`assert-report.json`](assert-report.json)：

| 组 | 场景 | PASS/FAIL |
|---|---|---|
| S1（25 项） | 段一标完只刷三视一致、即迁摘要、逻2 行不动、迁迹/投影、水位请求拒绝与回滚、**进程重启持久**、对账幂等 | 25/0 |
| S2（10 项） | 段二写 `标坏甲`：回执落物13、盘面新字节、映射不回物4、读回/核读通过、册面投影与 io_log | 10/0 |
| S3（7 项） | 段三 `标坏半1`：请求失败点名水位、坏块列表回到 `[2]`、映射三元组 `(4,1,对齐)`、盘面物4 在用 `主4`、迁迹无残留、**库内 blocks 整体回滚** | 7/0 |
| S4（13 项） | 段四副卡 media_id 旁读基线/前后全量一致 + 库内副卡快照逐行一致、卡名不变；连标物4→13、物5→14 且第一块不被改回；物5 同听法读回通过；两条迁迹 | 13/0 |
| S5（7 项） | 旧库夹具启动即补迁、首屏三视暴露、`启动补迁` 留痕、逻2→物12 不受影响、二次启动幂等（补迁事件仅 1） | 7/0 |
| **合计** | | **62 / 0**，退出码 0 |

各段机器快照：[`seg1-three-views.json`](seg1-three-views.json)、[`seg2-write-evidence.json`](seg2-write-evidence.json)、[`seg3-rollback.json`](seg3-rollback.json)、[`seg4-subcard-sideread.json`](seg4-subcard-sideread.json)、[`seg5-legacy.json`](seg5-legacy.json)。

### 3.3 额外不变量（题目点名项逐条对应）

- 种子逻2→物12/第2代在标物4、标物5、重启、旧库对账四种情形下均未被改写（S1-03/S1-26/S5-14）；
- 进程重启后映射落点与坏块列表持久（S1-50/S1-51），当前卡仍主存卡（S1-52）；
- 连续标物4、物5 不静默回改第一块映射（S4-20）；
- 物5 带字节标坏后的读出/核读与物4 同一听法（S4-30）；
- 旧库「坏块仍对齐挂」在启动后第一次刷新前由启动对账暴露并修复（S5 全组）；
- 标记控件缺失/绕过的风险由浏览器脚本固定等待 `bad-mark-button` 且按真实点击驱动；断言侧标记入口只有 `POST /api/坏块/标记`，页序驱动不经过 Rules 页。

## 4. 四段浏览器截图对拍（UI 证据）

工具链：容器无 root 且缺 Chromium 系统库，`verify/setup_browser_libs.sh` 从 tuna 的 Debian bookworm 源逐包下载签名 deb 解压到 `verify/.sysroot`（Chromium 156 + GTK/NSS/Mesa/音频等闭包 + 文泉驿正黑中文字体，另补 libxau6/libxdmcp6/libavahi-*/libfribidi0/libgraphite2-3/libthai0/libdatrie1/libmpg123-0/libout123-0 等传递依赖），`verify/run_shoot.sh` 注入 `LD_LIBRARY_PATH`（含 pulse 私有库目录）与 `FONTCONFIG_FILE` 后运行 `verify/shoot_ui.py`；后者起 3 个后端（12761 段一+段二、12762 水位段三、12763 段四）与 3 个静态反代（7801–7803，服务 `frontend/dist`），用 Playwright 驱动真实构建产物按固定页序操作并做浏览器侧机判。中文字体渲染另经 `shots/smoke-cjk.png` 目检（汉字/箭头无方框）。

**运行结果：`bash verify/run_shoot.sh` 退出码 0；`shots/manifest.json` 记录 20 张分段截图、`failures: []`；运行日志 `shoot-run.log` 末行「四段浏览器对拍全部通过」。** 20 张 PNG 均已逐张落盘并抽查目检（seg1-01/02/03、seg2-01、seg3-01、seg4-00/02/05），中文与配色正常。

| 段 | 截图（PNG+同名 txt） | 浏览器侧机判与页面实采文本 | 结果 |
|---|---|---|---|
| ① 标完只刷 | `seg1-01..04`（4 张） | 绿条原文「物4 已标坏（标坏当下）：逻4 同一拍立刻离开物4 → **物13**（第2代·对齐，旧字节「主4」已携到备块）」；映射行 `data-phys=13` 且顶部 `map-consistent` 绿条；盘面物4 红框已坏/无映射、物13 绿框在用/挂逻4/载荷主4；重开坏块物4 仍在 | ✅ 通过 |
| ② 写入标坏甲 | `seg2-01..06`（6 张） | 回执原文「逻4 → 物13 · 第2代 · 在用 · 对齐 **标坏甲**」，无「→ 物4」；读回含「通过」；写入后映射仍物13（`seg1-02` 与 `seg2-03` PNG 同尺寸同态）；盘面物13 显示标坏甲；迁迹含标坏 4→13；核读投影 `物13·对齐·标坏甲` | ✅ 通过 |
| ③ 半截回退 | `seg3-01..03`（3 张） | 红条原文「**水位标坏半1**：映射改到一半，主动失败；事务回滚标前」；坏块表仅物2（`bad-row-4` 不存在）；映射逻4 `data-phys=4`/第1代；盘面物4 恢复在用/主4 | ✅ 通过 |
| ④ 副卡旁读+连标+物5 | `seg4-00..06`（7 张） | 连标后映射 `data-phys=("13","14")`（逻4 未被第二块改回、逻5→物14 第2代）；物5 读回回执原文「逻5 → 物14 · 第2代 · 在用 · 对齐 **主5** **通过**」；介质页主存卡当前=是/副卡=否；`seg4-00` 与 `seg4-06` 副卡 JSON 截图同尺寸且脚本断言前后快照逐字相等（副卡物4 始终 `在用/副4/逻4`） | ✅ 通过 |

截图口径（每张图的图内必现事实与机判）见 [`../截图口径.md`](../截图口径.md)；manifest 还保存了 `seg1.bad_notice`、`seg2.write_receipt`、`seg3.error`、`seg4.verify5_receipt` 四段关键页面文本。

## 5. 复现方式（摘要）

```bash
# 功能断言：先红（旧码）/ 后绿（新码）
SPAREMAP_VERIFY_BACKEND=/workspace/verify/oldroot/backend \
  /workspace/verify/.venv/bin/python /workspace/verify/run_assertions.py
/workspace/verify/.venv/bin/python /workspace/verify/run_assertions.py

# 浏览器四段截图（首次需先准备 sysroot）
bash /workspace/verify/setup_browser_libs.sh
bash /workspace/verify/run_shoot.sh
```

完整环境、端口、拓扑与产物索引见 [`../README.md`](../README.md)；每张截图的可核判据见 [`../截图口径.md`](../截图口径.md)。

## 6. 备注与边界

- 本次只在工作树修改与 `verify/` 验证台内作业，**未做 git commit**（按约定等待用户明确指示）。
- `verify/.venv`、`.sysroot`、`debs`、`apt`、`runtime`、`.npm-cache` 为可重建的本地工具链/临时产物；证据日志与 JSON、PNG、脚本、文档、`oldroot` 为可复核交付物。
- 浏览器使用 Debian 官方 Chromium 156 而非 Playwright 1.65 自带的 159（后者构建下载在本环境出口被 CDN 网关拦截、国内镜像无对应修订）；二者对本验证所用 goto/fill/click/wait/screenshot/CDP 基础能力无差异，且所有业务判定同时有 API 层 62 项断言兜底。
