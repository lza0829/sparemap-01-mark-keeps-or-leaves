#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
备块楔 · 标坏当下（听标坏这一下，映射立刻离开坏物理块）四段对拍断言套件。

用法（用装好 fastapi/uvicorn 的 venv）：
    .venv/bin/python verify/run_assertions.py            # 跑全部组，自动拉起/杀掉后端
    .venv/bin/python verify/run_assertions.py --group seg1

每组用独立临时库 + 独立 uvicorn 进程；证据快照写到 verify/evidence/。
纯标准库 HTTP/SQLite，断言只认 HTTP 接口与库内事实，不依赖前端记忆。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # /workspace
# 可用 SPAREMAP_VERIFY_BACKEND 指向一份旧代码 checkout，做「先红」对拍
BACKEND = Path(os.environ.get("SPAREMAP_VERIFY_BACKEND", str(ROOT / "backend")))
HERE = Path(__file__).resolve().parent
RUNTIME = HERE / "runtime"
EVID = HERE / "evidence"
RUNTIME.mkdir(exist_ok=True)
EVID.mkdir(exist_ok=True)

WATERMARK = "标坏半1"


# ---------------------------------------------------------------- 报告
class Report:
    def __init__(self):
        self.checks: list[dict] = []
        self.lines: list[str] = []

    def log(self, msg: str = ""):
        print(msg)
        self.lines.append(msg)

    def check(self, cid: str, name: str, cond, detail: str = "") -> bool:
        ok = bool(cond)
        self.checks.append({"id": cid, "name": name, "ok": ok, "detail": str(detail)[:1200]})
        self.log(f"[{'PASS' if ok else 'FAIL'}] {cid}  {name}" + (f"  — {detail}" if detail and not ok else ""))
        return ok

    def section(self, title: str):
        self.log(f"\n========== {title} ==========")

    def dump(self, name: str, payload):
        p = EVID / name
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def summary(self) -> int:
        n_pass = sum(1 for c in self.checks if c["ok"])
        n_fail = len(self.checks) - n_pass
        self.log(f"\n----- 合计 {len(self.checks)} 项：PASS {n_pass} / FAIL {n_fail} -----")
        (EVID / "assert-report.json").write_text(
            json.dumps({"pass": n_pass, "fail": n_fail, "checks": self.checks},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        (EVID / "assert-log.txt").write_text("\n".join(self.lines), encoding="utf-8")
        return 1 if n_fail else 0


# ---------------------------------------------------------------- HTTP / DB
def http(base: str, method: str, path: str, body=None, timeout: int = 20):
    sp = urlsplit(path)
    url = base.rstrip("/") + quote(sp.path, safe="/")
    if sp.query:
        url += "?" + sp.query
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8")
            return resp.status, (json.loads(text) if text else None)
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        try:
            data = json.loads(text)
        except Exception:
            data = {"raw": text}
        return e.code, data


def db_connect(dbpath: Path):
    conn = sqlite3.connect(str(dbpath), timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def db_all(dbpath: Path, sql: str, args=()):
    conn = db_connect(dbpath)
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


# ---------------------------------------------------------------- 服务进程
class Server:
    def __init__(self, port: int, dbpath: Path, fault: str | None = None, name: str = "srv", wipe: bool = True):
        self.port = port
        self.dbpath = dbpath
        self.fault = fault
        self.name = name
        self.wipe = wipe
        self.proc: subprocess.Popen | None = None
        self.base = f"http://127.0.0.1:{port}/api"

    def start(self, wait: float = 40, fresh: bool | None = None):
        env = os.environ.copy()
        env["SPAREMAP_DB"] = str(self.dbpath)
        if self.fault:
            env["SPAREMAP_FAULT"] = self.fault
        do_wipe = self.wipe if fresh is None else fresh
        if do_wipe and self.dbpath.exists():
            self.dbpath.unlink()
        if do_wipe:
            for suffix in ("-wal", "-shm"):
                p = Path(str(self.dbpath) + suffix)
                if p.exists():
                    p.unlink()
        logf = open(EVID / f"server-{self.name}.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
            cwd=str(BACKEND), env=env, stdout=logf, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        deadline = time.time() + wait
        last = ""
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server {self.name} exited early, see {EVID/'server-'+self.name+'.log'}")
            try:
                st, data = http(self.base, "GET", "/健康", timeout=3)
                if st == 200 and data and data.get("状态") == "正常":
                    return self
            except Exception as e:
                last = str(e)
            time.sleep(0.4)
        raise RuntimeError(f"server {self.name} not ready: {last}")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
                self.proc.wait(timeout=10)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None

    def restart(self):
        self.stop()
        time.sleep(0.8)
        return self.start(fresh=False)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


# ---------------------------------------------------------------- 视图工具
def get_map_row(rep: Report, srv: Server, lba: int, media_id=None):
    path = "/映射" + (f"?media_id={media_id}" if media_id is not None else "")
    st, rows = http(srv.base, "GET", path)
    if st != 200:
        rep.check(f"map-get-{lba}-{media_id}", "GET /映射 200", False, f"status={st} data={rows}")
        return None, rows
    row = next((r for r in rows if r["lba"] == lba), None)
    return row, rows


def get_face(srv: Server, media_id=None):
    path = "/盘面" + (f"?media_id={media_id}" if media_id is not None else "")
    st, cells = http(srv.base, "GET", path)
    return st, cells


def face_cell(cells, phys):
    return next((c for c in cells if c["phys_no"] == phys), None)


def get_bad(srv: Server, media_id=None):
    path = "/坏块" + (f"?media_id={media_id}" if media_id is not None else "")
    st, rows = http(srv.base, "GET", path)
    return st, rows


def stance_of(srv: Server, lba: int, bad_phys: int):
    """返回某逻辑号相对其标坏物理块的对拍结论：'离开' 或 '仍挂'。"""
    row, _ = get_map_row(Report(), srv, lba)  # 轻量；调用方自行记断言
    if row is None:
        return "无映射"
    return "离开" if row["phys_no"] != bad_phys else "仍挂"


# ---------------------------------------------------------------- 组1：标完只刷（+故障回滚探针 + 重启持久）
def group_seg1(rep: Report):
    rep.section("段一 · 标完只刷（夹具：标坏当下物4不写）")
    dbp = RUNTIME / "g1-seg1.db"
    with Server(12741, dbp, name="g1") as srv:
        st, cur = http(srv.base, "GET", "/介质/当前")
        rep.check("S1-01-current-card", "当前介质是主存卡", st == 200 and cur and cur["name"] == "主存卡", cur)
        st, medias = http(srv.base, "GET", "/介质")
        sub = next((m for m in medias if m["name"] == "副卡"), None)
        rep.check("S1-02-sub-card-seed", "副卡种子 8 数据块/3 备块/非当前",
                  sub and sub["data_count"] == 8 and sub["spare_count"] == 3 and sub["active"] == "否", sub)

        m2, allmap = get_map_row(rep, srv, 2)
        rep.check("S1-03-seed-lba2-migrated", "种子逻2已迁到物12·第2代·对齐（不被标物4改写）",
                  m2 and m2["phys_no"] == 12 and m2["generation"] == 2 and m2["align"] == "对齐", m2)
        st, bad0 = get_bad(srv)
        rep.check("S1-04-seed-bad-only-2", "初始坏块列表只有物2",
                  st == 200 and [r["phys_no"] for r in bad0] == [2], [r["phys_no"] for r in bad0])

        m4_before, _ = get_map_row(rep, srv, 4)
        rep.check("S1-05-lba4-before", "标前逻4对齐挂物4·第1代",
                  m4_before and m4_before["phys_no"] == 4 and m4_before["generation"] == 1 and m4_before["align"] == "对齐",
                  m4_before)
        st, face0 = get_face(srv)
        c4 = face_cell(face0, 4)
        rep.check("S1-06-face4-before", "标前盘面物4在用·字节主4",
                  c4 and c4["kind"] == "在用" and c4["payload"] == "主4" and c4["lba"] == 4, c4)

        # —— 核心动作：坏块页等价请求，只标坏，不做任何写入 ——
        st, mark = http(srv.base, "POST", "/坏块/标记", {"phys_no": 4})
        rep.check("S1-10-mark-ok", "POST /坏块/标记 物4 返回 200", st == 200 and mark and mark.get("kind") == "已坏",
                  f"status={st} body={mark}")
        moves = (mark or {}).get("迁移") or []
        rep.check("S1-11-mark-response-move", "标坏响应携带即迁摘要（逻4 离开物4）",
                  len(moves) == 1 and moves[0]["lba"] == 4 and moves[0]["from_phys"] == 4 and moves[0]["to_phys"] != 4,
                  mark)
        newp = moves[0]["to_phys"] if moves else None

        # —— 同一刷新窗：坏块列表 / 映射 / 盘面 三处快照一次性对拍 ——
        st_b, bad1 = get_bad(srv)
        st_m, maps1 = http(srv.base, "GET", "/映射")
        st_f, face1 = get_face(srv)
        snap = {"坏块": bad1, "映射": maps1, "盘面": face1, "标记响应": mark}
        rep.dump("seg1-three-views.json", snap)
        b4 = next((r for r in bad1 if r["phys_no"] == 4), None)
        m4 = next((r for r in maps1 if r["lba"] == 4), None)
        c4_after = face_cell(face1, 4)
        cnew = face_cell(face1, newp) if newp is not None else None
        window_verdict = "离开" if (b4 and b4["kind"] == "已坏" and m4 and m4["phys_no"] != 4 and m4["align"] == "对齐") else "仍挂/矛盾"
        rep.check("S1-20-window-verdict", "同一刷新窗三处只支持一种听法：离开",
                  window_verdict == "离开", f"verdict={window_verdict} bad4={b4} map4={m4}")
        rep.check("S1-21-bad-list-has-4", "坏块列表已含物4且为已坏", b4 and b4["kind"] == "已坏", b4)
        rep.check("S1-22-map4-left", "映射页逻4不再指物4，改指新备块且对齐·代次+1",
                  m4 and m4["phys_no"] != 4 and m4["align"] == "对齐" and m4["generation"] == 2, m4)
        rep.check("S1-23-face4-bad-no-map", "盘面物4=已坏且不再挂任何逻辑号",
                  c4_after and c4_after["kind"] == "已坏" and c4_after["lba"] is None and c4_after["align"] == "", c4_after)
        rep.check("S1-24-face-newspare-carried", f"盘面新落点物{newp}=在用·挂逻4·携走旧字节主4",
                  cnew and cnew["kind"] == "在用" and cnew["lba"] == 4 and cnew["align"] == "对齐" and cnew["payload"] == "主4",
                  cnew)
        hung_bad = [c for c in face1 if c["kind"] == "已坏" and c["lba"] is not None]
        rep.check("S1-25-global-no-hung-bad", "全局不变量：没有任何映射对齐挂在已坏块上", not hung_bad, hung_bad)
        m2_after = next((r for r in maps1 if r["lba"] == 2), None)
        rep.check("S1-26-lba2-row-untouched", "种子逻2行（物12/第2代）未被标物4改写",
                  m2_after and m2_after["phys_no"] == 12 and m2_after["generation"] == 2 and m2_after["align"] == "对齐",
                  m2_after)

        st, trail = http(srv.base, "GET", "/迁迹")
        t4 = [t for t in trail if t.get("lba") == 4 and t.get("kind") == "标坏"]
        rep.check("S1-30-trail-mark-move", "迁迹有标坏事件：逻4 物4→新备块",
                  any(t["from_phys"] == 4 and t["to_phys"] == newp for t in t4), t4[:3])
        st, ver = http(srv.base, "GET", "/核读")
        pv = [v for v in ver if v.get("kind") == "映射" and f"逻4→物{newp}" in (v.get("projection") or "")]
        rep.check("S1-31-verify-projection", "核读投影含 逻4→物{newp}", bool(pv), pv[:2])

        # —— 显式水位故障探针（请求级）：标物5，掐在映射改到一半 ——
        st, fault_resp = http(srv.base, "POST", "/坏块/标记", {"phys_no": 5, "fault": WATERMARK})
        rep.check("S1-40-fault-request-rejected", "带水位的标记请求失败（5xx/4xx 且点名水位）",
                  st >= 400 and WATERMARK in json.dumps(fault_resp, ensure_ascii=False), f"status={st} resp={fault_resp}")
        st_b, bad_f = get_bad(srv)
        m5_f, _ = get_map_row(rep, srv, 5)
        c5_f = face_cell(get_face(srv)[1], 5)
        rep.check("S1-41-fault-rollback-list", "水位失败后坏块列表不含物5（回到标前）",
                  all(r["phys_no"] != 5 for r in bad_f), [r["phys_no"] for r in bad_f])
        rep.check("S1-42-fault-rollback-map", "水位失败后逻5仍指物5·第1代·对齐（映射无半改）",
                  m5_f and m5_f["phys_no"] == 5 and m5_f["generation"] == 1 and m5_f["align"] == "对齐", m5_f)
        rep.check("S1-43-fault-rollback-face", "水位失败后盘面物5仍在用·字节主5",
                  c5_f and c5_f["kind"] == "在用" and c5_f["payload"] == "主5", c5_f)

        # —— 进程拉起（重启）后映射与坏块列表仍在，且对账幂等 ——
        srv.restart()
        st, maps_r = http(srv.base, "GET", "/映射")
        m4_r = next((r for r in maps_r if r["lba"] == 4), None)
        st, bad_r = get_bad(srv)
        rep.check("S1-50-restart-map-persist", "重启后逻4仍指物%s（迁移持久化）" % newp,
                  m4_r and m4_r["phys_no"] == newp and m4_r["generation"] == 2, m4_r)
        rep.check("S1-51-restart-bad-persist", "重启后坏块列表仍含物4、物2",
                  {r["phys_no"] for r in bad_r} >= {2, 4}, [r["phys_no"] for r in bad_r])
        st, cur_r = http(srv.base, "GET", "/介质/当前")
        rep.check("S1-52-restart-current-card", "重启后当前卡仍是主存卡", cur_r and cur_r["name"] == "主存卡", cur_r)
        conn = db_connect(dbp)
        n_repair = conn.execute("SELECT COUNT(*) n FROM trail_events WHERE kind='启动补迁' AND lba=4").fetchone()["n"]
        conn.close()
        rep.check("S1-53-reconcile-idempotent", "重启对账不重复迁逻4（无重复启动补迁事件）", n_repair == 0, f"n={n_repair}")


# ---------------------------------------------------------------- 组2：写入标坏甲
def group_seg2(rep: Report):
    rep.section("段二 · 标坏后再写一笔新字节「标坏甲」")
    dbp = RUNTIME / "g2-seg2.db"
    with Server(12742, dbp, name="g2") as srv:
        st, mark = http(srv.base, "POST", "/坏块/标记", {"phys_no": 4})
        newp = (mark.get("迁移") or [{}])[0].get("to_phys")
        rep.check("S2-01-mark4", "先标物4并即迁", st == 200 and newp is not None and newp != 4, mark)

        st, wr = http(srv.base, "POST", "/读写/写入", {"lba": 4, "payload": "标坏甲"})
        rep.check("S2-10-write-ok", "写入逻4「标坏甲」200", st == 200 and wr, f"status={st} body={wr}")
        rep.check("S2-11-receipt-land-newspare", f"读写回执落点是新备块物{newp}，不是已坏物4",
                  wr and wr["phys_no"] == newp and wr["phys_no"] != 4 and wr["align"] == "对齐"
                  and wr["kind"] == "在用" and wr["payload"] == "标坏甲", wr)

        st, face = get_face(srv)
        cnew = face_cell(face, newp)
        c4 = face_cell(face, 4)
        rep.check("S2-20-face-new-bytes", f"盘面物{newp}显示新字节标坏甲·挂逻4",
                  cnew and cnew["payload"] == "标坏甲" and cnew["lba"] == 4 and cnew["kind"] == "在用", cnew)
        rep.check("S2-21-face-bad4-stale-not-target", "盘面物4仍已坏且无映射，旧字节主4只是坏块残迹",
                  c4 and c4["kind"] == "已坏" and c4["lba"] is None and c4["payload"] == "主4", c4)

        m4, _ = get_map_row(rep, srv, 4)
        rep.check("S2-22-map-stays-newp", "写入后映射逻4仍指新备块（不会被写回物4）",
                  m4 and m4["phys_no"] == newp, m4)

        st, rd = http(srv.base, "POST", "/读写/读出", {"lba": 4})
        rep.check("S2-30-read-new-bytes", "读出逻4得到标坏甲，来自新备块而非物4旧字节",
                  st == 200 and rd and rd["phys_no"] == newp and rd["payload"] == "标坏甲"
                  and rd["kind"] == "在用", rd)

        st, vb = http(srv.base, "POST", "/读写/读回", {"lba": 4})
        rep.check("S2-40-verify-pass", "读回校验通过且口径一致",
                  st == 200 and vb and vb.get("verify") == "通过" and vb["payload"] == "标坏甲" and vb["phys_no"] == newp, vb)

        st, _ = http(srv.base, "POST", "/核读/刷新", {})
        st, ver = http(srv.base, "GET", "/核读")
        note = [v for v in ver if v.get("kind") == "册面" and v.get("ref_id") == 4]
        rep.check("S2-50-verify-page-lines", "核读册面投影：逻4 物{newp}·对齐·标坏甲".format(newp=newp),
                  bool(note) and f"物{newp}" in note[0]["projection"] and "标坏甲" in note[0]["projection"], note[:2])

        logs = db_all(dbp, "SELECT op,lba,phys_no,payload,result FROM io_log WHERE lba=4 ORDER BY id")
        last_write = [r for r in logs if r["op"] == "写"][-1:]
        rep.check("S2-60-iolog-receipt", "io_log 最后一笔写逻4落在新备块（无写回物4的对齐成功账）",
                  bool(last_write) and last_write[0]["phys_no"] == newp and last_write[0]["payload"] == "标坏甲",
                  last_write)
        rep.dump("seg2-write-evidence.json", {"mark": mark, "write": wr, "read": rd, "verify": vb,
                                              "face_new": cnew, "face_bad4": c4, "map4": m4})


# ---------------------------------------------------------------- 组3：水位半截回退（环境水位，模拟UI无 fault 字段的真实点击）
def group_seg3(rep: Report):
    rep.section("段三 · 水位标坏半1 掐在映射改到一半 → 坏块列表与映射同回标前")
    dbp = RUNTIME / "g3-seg3.db"
    with Server(12743, dbp, fault=WATERMARK, name="g3-fault") as srv:
        st, bad_pre = get_bad(srv)
        m4_pre, _ = get_map_row(rep, srv, 4)
        c4_pre = face_cell(get_face(srv)[1], 4)
        pre_trail_n = db_all(dbp, "SELECT COUNT(*) n FROM trail_events")[0]["n"]
        rep.check("S3-01-prestate", "标前：坏块仅物2；逻4→物4第1代对齐；物4在用主4",
                  [r["phys_no"] for r in bad_pre] == [2] and m4_pre["phys_no"] == 4
                  and c4_pre["kind"] == "在用" and c4_pre["payload"] == "主4",
                  {"bad": [r["phys_no"] for r in bad_pre], "map4": m4_pre})

        # 与坏块页按钮完全相同的请求体（不带 fault），水位由进程环境注入
        st, resp = http(srv.base, "POST", "/坏块/标记", {"phys_no": 4})
        rep.check("S3-10-half-failed", "半截标坏请求失败并点名水位标坏半1",
                  st >= 400 and WATERMARK in json.dumps(resp, ensure_ascii=False), f"status={st} resp={resp}")

        st, bad_post = get_bad(srv)
        m4_post, maps_post = get_map_row(rep, srv, 4)
        c4_post = face_cell(get_face(srv)[1], 4)
        post_trail_n = db_all(dbp, "SELECT COUNT(*) n FROM trail_events")[0]["n"]
        rep.check("S3-20-bad-list-rollback", "回退后坏块列表与标前完全一致（不含物4，禁止列表已含4）",
                  [r["phys_no"] for r in bad_post] == [2], [r["phys_no"] for r in bad_post])
        rep.check("S3-21-map-rollback", "回退后逻4与标前完全一致：仍指物4·第1代·对齐（禁止映射半改）",
                  m4_post == m4_pre or (m4_post and m4_pre and m4_post["phys_no"] == 4
                                        and m4_post["generation"] == 1 and m4_post["align"] == "对齐"
                                        and m4_post["id"] == m4_pre["id"]),
                  {"pre": m4_pre, "post": m4_post})
        rep.check("S3-22-face-rollback", "回退后盘面物4恢复在用·字节主4",
                  c4_post and c4_post["kind"] == "在用" and c4_post["payload"] == "主4", c4_post)
        rep.check("S3-23-no-trail-leftover", "回退后迁迹表无半截标坏残留事件", post_trail_n == pre_trail_n,
                  {"pre": pre_trail_n, "post": post_trail_n})
        rows = db_all(dbp, "SELECT kind,payload FROM blocks WHERE media_id=1 AND phys_no=4")
        rep.check("S3-24-db-block-rollback", "库内 blocks 物4 确为在用（事务整体回滚）",
                  rows and rows[0]["kind"] == "在用", rows)
        rep.dump("seg3-rollback.json", {"status": st, "error": resp, "bad_post": bad_post,
                                         "map4_post": m4_post, "face4_post": c4_post})


# ---------------------------------------------------------------- 组4：副卡旁读 + 连续标4标5 + 物5同一听法
def group_seg4(rep: Report):
    rep.section("段四 · 副卡同号块旁读不变；连续标物4再标物5；物5与物4同一听法")
    dbp = RUNTIME / "g4-seg4.db"
    with Server(12744, dbp, name="g4") as srv:
        sub_before_blocks = db_all(dbp, "SELECT phys_no,kind,payload,wear,soft_hits FROM blocks WHERE media_id=2 ORDER BY phys_no")
        sub_before_maps = db_all(dbp, "SELECT lba,phys_no,generation,align FROM map_rows WHERE media_id=2 ORDER BY lba")
        st, sub_face_before = get_face(srv, media_id=2)
        st, sub_maps_before = http(srv.base, "GET", "/映射?media_id=2")
        c_sub4 = face_cell(sub_face_before, 4)
        m_sub4 = next((r for r in sub_maps_before if r["lba"] == 4), None)
        rep.check("S4-01-subcard-side-before", "旁读基线：副卡物4在用·字节副4·逻4对齐挂物4",
                  c_sub4 and c_sub4["kind"] == "在用" and c_sub4["payload"] == "副4" and c_sub4["lba"] == 4
                  and m_sub4 and m_sub4["phys_no"] == 4, {"face4": c_sub4, "map4": m_sub4})
        st, cur = http(srv.base, "GET", "/介质/当前")
        rep.check("S4-02-current-name-main", "全程介质当前卡名保持主存卡", cur and cur["name"] == "主存卡", cur)

        st, mk4 = http(srv.base, "POST", "/坏块/标记", {"phys_no": 4})
        p4 = (mk4.get("迁移") or [{}])[0].get("to_phys")
        rep.check("S4-10-mark4", "连续第一块：标物4即迁", st == 200 and p4 == 13, mk4)

        st, mk5 = http(srv.base, "POST", "/坏块/标记", {"phys_no": 5})
        moves5 = mk5.get("迁移") or []
        p5 = moves5[0]["to_phys"] if moves5 else None
        rep.check("S4-11-mark5", "连续第二块：标物5即迁到下一块空闲备块物14",
                  st == 200 and p5 == 14 and moves5[0].get("carried_payload") == "主5", mk5)

        maps = http(srv.base, "GET", "/映射")[1]
        m4 = next(r for r in maps if r["lba"] == 4)
        m5 = next(r for r in maps if r["lba"] == 5)
        rep.check("S4-20-first-mapping-not-reverted", "标物5后逻4仍指物13·第2代（第二块不得把第一块映射改回）",
                  m4["phys_no"] == 13 and m4["generation"] == 2 and m4["align"] == "对齐", m4)
        rep.check("S4-21-map5-left", "逻5已离开物5指物14·第2代·对齐",
                  m5["phys_no"] == 14 and m5["generation"] == 2 and m5["align"] == "对齐", m5)

        face = get_face(srv)[1]
        c13, c14, c4, c5 = face_cell(face, 13), face_cell(face, 14), face_cell(face, 4), face_cell(face, 5)
        rep.check("S4-22-face-both-consistent", "盘面：物4/物5均已坏无映射；物13挂逻4携主4、物14挂逻5携主5",
                  c4["kind"] == "已坏" and c4["lba"] is None and c5["kind"] == "已坏" and c5["lba"] is None
                  and c13["kind"] == "在用" and c13["lba"] == 4 and c13["payload"] == "主4"
                  and c14["kind"] == "在用" and c14["lba"] == 5 and c14["payload"] == "主5",
                  {"物4": c4, "物5": c5, "物13": c13, "物14": c14})

        st, rd5 = http(srv.base, "POST", "/读写/读出", {"lba": 5})
        st, vb5 = http(srv.base, "POST", "/读写/读回", {"lba": 5})
        st, rd4 = http(srv.base, "POST", "/读写/读出", {"lba": 4})
        st, vb4 = http(srv.base, "POST", "/读写/读回", {"lba": 4})
        verdict4 = {"离开": rd4.get("phys_no") == 13 and rd4.get("payload") == "主4" and vb4.get("verify") == "通过"}
        verdict5 = {"离开": rd5.get("phys_no") == 14 and rd5.get("payload") == "主5" and vb5.get("verify") == "通过"}
        rep.check("S4-30-read5-same-listening", "物5有字节时标坏，读出/核读与物4同一听法（即迁+携字节+通过）",
                  verdict4["离开"] and verdict5["离开"], {"read4": rd4, "verify4": vb4, "read5": rd5, "verify5": vb5})

        trail = http(srv.base, "GET", "/迁迹")[1]
        t4 = [t for t in trail if t.get("kind") == "标坏" and t.get("lba") == 4]
        t5 = [t for t in trail if t.get("kind") == "标坏" and t.get("lba") == 5]
        rep.check("S4-40-trail-both", "迁迹同时保留 逻4 4→13 与 逻5 5→14 两条标坏迁迹",
                  any(t["from_phys"] == 4 and t["to_phys"] == 13 for t in t4)
                  and any(t["from_phys"] == 5 and t["to_phys"] == 14 for t in t5),
                  {"t4": t4, "t5": t5})

        # —— 副卡旁读后比对（HTTP 旁读 + 库内全量快照）——
        st, sub_face_after = get_face(srv, media_id=2)
        st, sub_maps_after = http(srv.base, "GET", "/映射?media_id=2")
        c_sub4_after = face_cell(sub_face_after, 4)
        m_sub4_after = next((r for r in sub_maps_after if r["lba"] == 4), None)
        sub_blocks_after = db_all(dbp, "SELECT phys_no,kind,payload,wear,soft_hits FROM blocks WHERE media_id=2 ORDER BY phys_no")
        sub_maps_db_after = db_all(dbp, "SELECT lba,phys_no,generation,align FROM map_rows WHERE media_id=2 ORDER BY lba")
        sub_trail_n = db_all(dbp, "SELECT COUNT(*) n FROM trail_events WHERE media_id=2")[0]["n"]
        rep.check("S4-50-subcard-face-unchanged", "副卡盘面同号物4旁读前后不变（在用·副4·挂逻4）",
                  c_sub4_after == c_sub4 or (c_sub4_after and c_sub4_after["kind"] == "在用"
                                             and c_sub4_after["payload"] == "副4" and c_sub4_after["lba"] == 4),
                  {"before": c_sub4, "after": c_sub4_after})
        rep.check("S4-51-subcard-map-unchanged", "副卡映射逻4仍指物4·第1代·对齐",
                  m_sub4_after and m_sub4_after["phys_no"] == 4 and m_sub4_after["generation"] == 1
                  and m_sub4_after["align"] == "对齐", m_sub4_after)
        rep.check("S4-52-subcard-db-snapshot-identical", "库内副卡 blocks/map_rows 全量快照与标坏前逐行一致（同号块不被带走）",
                  sub_before_blocks == sub_blocks_after and sub_before_maps == sub_maps_db_after,
                  {"blocks_diff": [a for a, b in zip(sub_before_blocks, sub_blocks_after) if a != b],
                   "maps_diff": [a for a, b in zip(sub_before_maps, sub_maps_db_after) if a != b],
                   "trail_events_media2": sub_trail_n})
        st, medias = http(srv.base, "GET", "/介质")
        sub_now = next(m for m in medias if m["name"] == "副卡")
        cur_now = next(m for m in medias if m["active"] == "是")
        rep.check("S4-53-card-names-unchanged", "介质名全程不变：当前卡=主存卡，副卡仍名副卡",
                  cur_now["name"] == "主存卡" and sub_now["name"] == "副卡" and sub_now["active"] == "否", medias)
        rep.dump("seg4-subcard-sideread.json", {
            "sub_before_face": sub_face_before, "sub_after_face": sub_face_after,
            "sub_before_maps": sub_maps_before, "sub_after_maps": sub_maps_after,
            "main_maps": maps, "main_face": face,
        })


# ---------------------------------------------------------------- 组5：旧库已坏仍对齐挂着 → 启动第一次刷新即暴露/修复
def build_legacy_db(dbp: Path):
    """用应用自身种子建库，再模拟旧代码「标坏只改状态、映射不动」留下的旧库。"""
    os.environ["SPAREMAP_DB"] = str(dbp)
    sys.path.insert(0, str(BACKEND))
    # 确保以全新进程语义导入（本脚本可能已导入过 sqlite 等，无妨）
    from app.seed import seed_if_empty  # noqa
    seed_if_empty()
    conn = db_connect(dbp)
    try:
        conn.execute("UPDATE blocks SET kind='已坏' WHERE media_id=1 AND phys_no=4")
        conn.execute(
            "INSERT INTO trail_events(media_id,kind,lba,from_phys,to_phys,detail,at) "
            "VALUES (1,'标坏',NULL,4,NULL,'旧库旧路径只改状态','2026-12-02T01:00:00Z')"
        )
        conn.commit()
        hung = conn.execute(
            "SELECT m.lba,m.phys_no,m.align,b.kind bk FROM map_rows m JOIN blocks b "
            "ON b.media_id=m.media_id AND b.phys_no=m.phys_no WHERE m.media_id=1 AND b.kind='已坏' "
        ).fetchall()
        return [dict(r) for r in hung]
    finally:
        conn.close()


def group_legacy(rep: Report):
    rep.section("段五 · 旧库（已坏仍被对齐挂着）启动后第一屏按所听暴露")
    dbp = RUNTIME / "g5-legacy.db"
    if dbp.exists():
        dbp.unlink()
    hung = build_legacy_db(dbp)
    rep.check("S5-01-legacy-fixture", "旧库夹具成立：逻4 对齐挂在已坏物4（另有种子逻2→物12 不受影响）",
              any(h["lba"] == 4 and h["phys_no"] == 4 and h["align"] == "对齐" and h["bk"] == "已坏" for h in hung), hung)
    with Server(12745, dbp, name="g5-legacy", wipe=False) as srv:
        st, maps = http(srv.base, "GET", "/映射")
        m4 = next((r for r in maps if r["lba"] == 4), None)
        rep.check("S5-10-first-refresh-map-repaired", "启动后第一次刷新：逻4已离开物4→空闲备块·对齐·代次+1",
                  st == 200 and m4 and m4["phys_no"] != 4 and m4["align"] == "对齐" and m4["generation"] == 2, m4)
        st, face = get_face(srv)
        c4 = face_cell(face, 4)
        cnew = face_cell(face, m4["phys_no"]) if m4 else None
        rep.check("S5-11-first-refresh-face", "第一屏盘面物4已坏无映射，新落点携主4",
                  c4 and c4["kind"] == "已坏" and c4["lba"] is None and cnew and cnew["kind"] == "在用"
                  and cnew["lba"] == 4 and cnew["payload"] == "主4", {"物4": c4, "新": cnew})
        st, bad = get_bad(srv)
        rep.check("S5-12-bad-list", "坏块列表同时含旧样物2与旧库物4", {r["phys_no"] for r in bad} >= {2, 4},
                  [r["phys_no"] for r in bad])
        trail = http(srv.base, "GET", "/迁迹")[1]
        rep.check("S5-13-startup-trail", "迁迹有启动补迁事件（旧库缝被启动对账接住）",
                  any(t.get("kind") == "启动补迁" and t.get("lba") == 4 and t.get("from_phys") == 4 for t in trail),
                  [t for t in trail if t.get("lba") == 4][:3])
        m2 = next(r for r in maps if r["lba"] == 2)
        rep.check("S5-14-seed-lba2-still-untouched", "旧库中种子逻2行仍指物12（对账只修挂坏行）",
                  m2["phys_no"] == 12 and m2["generation"] == 2, m2)
        # 再重启一次：幂等
        srv.restart()
        maps2 = http(srv.base, "GET", "/映射")[1]
        m4b = next(r for r in maps2 if r["lba"] == 4)
        conn = db_connect(dbp)
        n = conn.execute("SELECT COUNT(*) n FROM trail_events WHERE kind='启动补迁' AND lba=4").fetchone()["n"]
        conn.close()
        rep.check("S5-20-reconcile-idempotent-restart", "二次启动不重复迁：逻4落点不变，补迁事件仅1条",
                  m4b["phys_no"] == m4["phys_no"] and n == 1, {"map4": m4b, "repair_events": n})
        rep.dump("seg5-legacy.json", {"initial_hung": hung, "first_map4": m4, "second_map4": m4b})


GROUPS = {
    "seg1": group_seg1,
    "seg2": group_seg2,
    "seg3": group_seg3,
    "seg4": group_seg4,
    "legacy": group_legacy,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", choices=sorted(GROUPS), default=None)
    args = ap.parse_args()
    rep = Report()
    names = [args.group] if args.group else list(GROUPS)
    rc = 0
    for name in names:
        try:
            GROUPS[name](rep)
        except Exception as e:
            import traceback
            rep.check(f"GROUP-{name}-EXC", f"组 {name} 执行异常", False, traceback.format_exc()[-1500:])
            rc = 1
    code = rep.summary()
    return max(rc, code)


if __name__ == "__main__":
    sys.exit(main())
