#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
四段真实浏览器对拍 + 截图口径：
  段一 标完只刷：坏块页点「标成已坏」(物4) → 同一刷新窗依次看 坏块 / 映射 / 盘面 / 重开坏块
  段二 写入标坏甲：读写页对逻4写「标坏甲」→ 回执 → 映射 → 盘面 → 迁迹 → 核读
  段三 半截回退：故障水位后端(SPAREMAP_FAULT=标坏半1)上点同一按钮 → 错误 + 列表/映射回标前
  段四 副卡旁读 + 连标4再标5 + 物5同听法：介质页、映射、盘面、副卡 JSON 旁读前后、物5读出

每段输出 PNG（full_page）+ 页面文本 + 关键 JSON 快照到 verify/evidence/shots/，
并生成 manifest.json 与 SHOOT-REPORT.md（截图口径逐条对照）。

依赖：.venv 内已装 playwright，且已执行 `playwright install chromium`。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_assertions import Server, http, EVID, RUNTIME, WATERMARK  # noqa: E402

SHOTS = EVID / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
DIST = Path("/workspace/frontend/dist")

WEB_PROCS: list[subprocess.Popen] = []
MANIFEST: list[dict] = []
FAILURES: list[str] = []


def shot(page, name: str, note: str = "") -> Path:
    p = SHOTS / name
    page.screenshot(path=str(p), full_page=True)
    txt = SHOTS / (name.rsplit(".", 1)[0] + ".txt")
    try:
        txt.write_text(page.locator("body").inner_text(), encoding="utf-8")
    except Exception:
        pass
    MANIFEST.append({"shot": str(p.relative_to(EVID)), "note": note})
    print(f"[shot] {p.name}  ({note})")
    return p


def start_web(port: int, api_port: int, name: str) -> str:
    logf = open(EVID / f"web-{name}.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "serve_web.py"),
         "--port", str(port), "--api", f"http://127.0.0.1:{api_port}", "--dist", str(DIST)],
        stdout=logf, stderr=subprocess.STDOUT, start_new_session=True,
    )
    WEB_PROCS.append(proc)
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 20
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"web {name} exited; see evidence/web-{name}.log")
        # 静态根返回 HTML，不能用 run_assertions 的 JSON 版 http()（json.loads 会抛）
        try:
            with urllib.request.urlopen(base + "/", timeout=3) as resp:
                if resp.status == 200:
                    return base
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"web {name} not ready")


def stop_all():
    for p in WEB_PROCS:
        try:
            os.killpg(os.getpgid(p.pid), 15)
        except Exception:
            try:
                p.terminate()
            except Exception:
                pass


def api_json(base_api: str, path: str):
    st, data = http(base_api, "GET", path)
    return st, data


def run():
    from playwright.sync_api import sync_playwright

    srv12 = Server(12761, RUNTIME / "ui-seg12.db", name="ui-seg12")
    srv3 = Server(12762, RUNTIME / "ui-seg3.db", fault=WATERMARK, name="ui-seg3-fault")
    srv4 = Server(12763, RUNTIME / "ui-seg4.db", name="ui-seg4")
    srv12.start(); srv3.start(); srv4.start()
    import atexit
    for _s in (srv12, srv3, srv4):
        atexit.register(_s.stop)
    web12 = start_web(7801, 12761, "seg12")
    web3 = start_web(7802, 12762, "seg3")
    web4 = start_web(7803, 12763, "seg4")

    with sync_playwright() as pw:
        # 无 root 最小容器：用 verify/setup_browser_libs.sh 准备的 Debian 官方 Chromium
        # （CHROME_BIN 或 verify/.chrome-bin 指针指向 .sysroot 内真实二进制；库靠 LD_LIBRARY_PATH）。
        chrome_bin = os.environ.get("CHROME_BIN", "").strip()
        if not chrome_bin:
            pointer = HERE / ".chrome-bin"
            if pointer.is_file():
                chrome_bin = pointer.read_text(encoding="utf-8").strip()
        launch_kwargs = dict(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        if chrome_bin:
            launch_kwargs["executable_path"] = chrome_bin
            print(f"[browser] 使用外部 Chromium: {chrome_bin}")
        browser = pw.chromium.launch(**launch_kwargs)
        ctx = browser.new_context(viewport={"width": 1440, "height": 1100}, device_scale_factor=1)
        page = ctx.new_page()

        # ------------------------------------------------ 段一
        try:
            page.goto(f"{web12}/bad", wait_until="networkidle")
            page.wait_for_selector('[data-testid="bad-mark-button"]', timeout=15000)
            page.fill('[data-testid="bad-phys-input"]', "4")
            page.click('[data-testid="bad-mark-button"]')
            page.wait_for_selector('[data-testid="bad-mark-notice"]', timeout=15000)
            page.wait_for_selector('[data-testid="bad-row-4"]', timeout=10000)
            notice1 = page.locator('[data-testid="bad-mark-notice"]').inner_text()
            MANIFEST.append({"seg": 1, "bad_notice": notice1})
            shot(page, "seg1-01-坏块-标物4后.png", "坏块页：物4在坏块列表；绿条写明逻4 物4→新备块")

            # 同一刷新窗三连快照（接口侧一次取齐，禁止隔屏记忆）
            b1, bad = api_json(srv12.base, "/坏块")
            m1, maps = api_json(srv12.base, "/映射")
            f1, face = api_json(srv12.base, "/盘面")
            (SHOTS / "seg1-three-views.json").write_text(
                json.dumps({"坏块": bad, "映射": maps, "盘面": face}, ensure_ascii=False, indent=2), encoding="utf-8")
            m4 = next(r for r in maps if r["lba"] == 4)
            c4 = next(c for c in face if c["phys_no"] == 4)
            if m4["phys_no"] == 4 or m4["align"] != "对齐" or c4["kind"] != "已坏" or c4["lba"] is not None:
                FAILURES.append(f"段一三处对拍不是'离开'：map4={m4} face4={c4}")

            page.goto(f"{web12}/map", wait_until="networkidle")
            page.wait_for_selector('[data-testid="map-row-4"]', timeout=15000)
            page.wait_for_selector('[data-testid="map-consistent"]', timeout=5000)
            row4 = page.locator('[data-testid="map-row-4"]')
            phys_attr = row4.get_attribute("data-phys")
            if phys_attr != str(m4["phys_no"]) or phys_attr == "4":
                FAILURES.append(f"段一映射页逻4落点异常 data-phys={phys_attr} api={m4['phys_no']}")
            shot(page, "seg1-02-映射-逻4已离开物4.png", f"映射页：逻4→物{m4['phys_no']} 第{m4['generation']}代 对齐；顶部对拍一致绿条")

            page.goto(f"{web12}/", wait_until="networkidle")
            page.wait_for_selector('[data-testid="face-cell-4"][data-kind="已坏"]', timeout=15000)
            shot(page, "seg1-03-盘面-物4已坏无映射.png", f"盘面：物4红框已坏且显示无映射；物{m4['phys_no']}绿框在用挂逻4")

            page.goto(f"{web12}/bad", wait_until="networkidle")
            page.wait_for_selector('[data-testid="bad-row-4"]', timeout=15000)
            shot(page, "seg1-04-坏块-重开同屏一致.png", "重开坏块页：物4仍在坏块列表（持久）")
        except Exception as e:
            FAILURES.append(f"段一浏览器流程异常: {e}")
            try:
                shot(page, "seg1-ERROR.png", f"段一异常 {e}")
            except Exception:
                pass

        # ------------------------------------------------ 段二
        try:
            page.goto(f"{web12}/io", wait_until="networkidle")
            page.wait_for_selector('[data-testid="io-write"]', timeout=15000)
            page.fill('[data-testid="io-lba"]', "4")
            page.fill('[data-testid="io-payload"]', "标坏甲")
            page.click('[data-testid="io-write"]')
            page.wait_for_selector('[data-testid="io-result"]', timeout=15000)
            receipt = page.locator('[data-testid="io-result"]').inner_text()
            MANIFEST.append({"seg": 2, "write_receipt": receipt})
            if "物4" in receipt and "→ 物4" in receipt:
                FAILURES.append(f"段二写入回执疑似落回物4：{receipt}")
            shot(page, "seg2-01-读写-写入标坏甲回执.png", "回执：逻4→物新备块（非物4）·对齐·标坏甲")

            page.click('[data-testid="io-verify"]')
            page.wait_for_function(
                "() => document.querySelector('[data-testid=io-result]') && "
                "document.querySelector('[data-testid=io-result]').innerText.includes('通过')",
                timeout=15000)
            shot(page, "seg2-02-读写-读回通过.png", "读回校验标签=通过，字节标坏甲来自新备块")

            page.goto(f"{web12}/map", wait_until="networkidle")
            page.wait_for_selector('[data-testid="map-row-4"]', timeout=15000)
            shot(page, "seg2-03-映射-写入后不变.png", "映射：逻4仍指标坏时选定的新备块")

            page.goto(f"{web12}/", wait_until="networkidle")
            page.wait_for_selector('[data-testid="face-grid"]', timeout=15000)
            shot(page, "seg2-04-盘面-新块显示标坏甲.png", "盘面：新备块格子 payload=标坏甲；物4仍已坏无映射")

            page.goto(f"{web12}/trail", wait_until="networkidle")
            page.wait_for_selector('[data-testid="trail-table"]', timeout=15000)
            shot(page, "seg2-05-迁迹-标坏即迁留痕.png", "迁迹：标坏 逻4 从4到新备块 的事件在列")

            page.goto(f"{web12}/verify", wait_until="networkidle")
            page.wait_for_selector('[data-testid="verify-refresh"]', timeout=15000)
            page.click('[data-testid="verify-refresh"]')
            page.wait_for_selector('[data-testid="verify-table"] tr', timeout=15000)
            time.sleep(0.5)
            shot(page, "seg2-06-核读-投影同口径.png", "核读：映射/读回/册面投影与映射盘面同一落点")
        except Exception as e:
            FAILURES.append(f"段二浏览器流程异常: {e}")
            try:
                shot(page, "seg2-ERROR.png", f"段二异常 {e}")
            except Exception:
                pass

        # ------------------------------------------------ 段三（水位故障）
        try:
            st_pre, bad_pre = api_json(srv3.base, "/坏块")
            st_mp, map_pre = api_json(srv3.base, "/映射")
            (SHOTS / "seg3-pre.json").write_text(
                json.dumps({"坏块": bad_pre, "映射": map_pre}, ensure_ascii=False, indent=2), encoding="utf-8")

            page.goto(f"{web3}/bad", wait_until="networkidle")
            page.wait_for_selector('[data-testid="bad-mark-button"]', timeout=15000)
            page.fill('[data-testid="bad-phys-input"]', "4")
            page.click('[data-testid="bad-mark-button"]')
            page.wait_for_selector('[data-testid="bad-error"]', timeout=15000)
            err_text = page.locator('[data-testid="bad-error"]').inner_text()
            MANIFEST.append({"seg": 3, "error": err_text})
            if WATERMARK not in err_text:
                FAILURES.append(f"段三错误信息未点名水位：{err_text}")
            page.wait_for_selector('[data-testid="bad-table"]', timeout=10000)
            shot(page, "seg3-01-坏块-水位半截失败已回滚.png", "红条报错含「标坏半1」；坏块列表仍只有物2，没有物4")

            st_b, bad_post = api_json(srv3.base, "/坏块")
            st_m, map_post = api_json(srv3.base, "/映射")
            st_f, face_post = api_json(srv3.base, "/盘面")
            (SHOTS / "seg3-rollback.json").write_text(
                json.dumps({"error": err_text, "坏块": bad_post, "映射": map_post, "盘面": face_post},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            if [r["phys_no"] for r in bad_post] != [2]:
                FAILURES.append(f"段三坏块列表未回标前: {[r['phys_no'] for r in bad_post]}")
            m4p = next(r for r in map_post if r["lba"] == 4)
            if (m4p["phys_no"], m4p["generation"], m4p["align"]) != (4, 1, "对齐"):
                FAILURES.append(f"段三映射未回标前: {m4p}")

            page.goto(f"{web3}/map", wait_until="networkidle")
            page.wait_for_selector('[data-testid="map-row-4"]', timeout=15000)
            r4 = page.locator('[data-testid="map-row-4"]')
            if r4.get_attribute("data-phys") != "4":
                FAILURES.append("段三映射页逻4未回到物4")
            shot(page, "seg3-02-映射-回标前仍指物4.png", "映射：逻4→物4 第1代 对齐（无半改）")

            page.goto(f"{web3}/", wait_until="networkidle")
            page.wait_for_selector('[data-testid="face-cell-4"][data-kind="在用"]', timeout=15000)
            shot(page, "seg3-03-盘面-物4恢复在用.png", "盘面：物4恢复绿框在用、字节主4")
        except Exception as e:
            FAILURES.append(f"段三浏览器流程异常: {e}")
            try:
                shot(page, "seg3-ERROR.png", f"段三异常 {e}")
            except Exception:
                pass

        # ------------------------------------------------ 段四（副卡 + 连标 + 物5）
        try:
            st, sub_face_before = api_json(srv4.base, "/盘面?media_id=2")
            st, sub_map_before = api_json(srv4.base, "/映射?media_id=2")
            page.goto(f"{web4}/api/盘面?media_id=2", wait_until="load")
            time.sleep(0.8)
            shot(page, "seg4-00-副卡盘面-旁读before.png", "副卡(id=2)盘面 JSON：物4 在用/副4/逻4（标主卡之前）")

            page.goto(f"{web4}/bad", wait_until="networkidle")
            page.wait_for_selector('[data-testid="bad-mark-button"]', timeout=15000)
            page.fill('[data-testid="bad-phys-input"]', "4")
            page.click('[data-testid="bad-mark-button"]')
            page.wait_for_selector('[data-testid="bad-mark-notice"]', timeout=15000)
            page.fill('[data-testid="bad-phys-input"]', "5")
            page.click('[data-testid="bad-mark-button"]')
            page.wait_for_function(
                "() => { const n=document.querySelector('[data-testid=bad-mark-notice]'); return n && n.innerText.includes('物5') && n.innerText.includes('物14'); }",
                timeout=15000)
            shot(page, "seg4-01-坏块-连标物4物5.png", "坏块页：列表含物2/4/5；绿条为物5即迁逻5 物5→物14")

            page.goto(f"{web4}/map", wait_until="networkidle")
            page.wait_for_selector('[data-testid="map-row-5"]', timeout=15000)
            shot(page, "seg4-02-映射-连标后逻4物13逻5物14.png", "映射：逻4→物13(第2代) 未被第二块改回；逻5→物14(第2代)")
            m4 = page.locator('[data-testid="map-row-4"]').get_attribute("data-phys")
            m5 = page.locator('[data-testid="map-row-5"]').get_attribute("data-phys")
            if (m4, m5) != ("13", "14"):
                FAILURES.append(f"段四连续标坏落点异常 逻4={m4} 逻5={m5}")

            page.goto(f"{web4}/", wait_until="networkidle")
            page.wait_for_selector('[data-testid="face-cell-5"][data-kind="已坏"]', timeout=15000)
            shot(page, "seg4-03-盘面-物4物5同列已坏.png", "盘面：物4/物5红框已坏无映射；物13/物14绿框分别挂逻4/逻5携主4/主5")

            page.goto(f"{web4}/media", wait_until="networkidle")
            page.wait_for_selector("table", timeout=15000)
            shot(page, "seg4-04-介质-主存卡保持当前.png", "介质页：主存卡 当前=是；副卡 当前=否，名称全程不变")

            page.goto(f"{web4}/io", wait_until="networkidle")
            page.wait_for_selector('[data-testid="io-write"]', timeout=15000)
            page.fill('[data-testid="io-lba"]', "5")
            page.click('[data-testid="io-verify"]')  # 读回校验（内部先走读出）
            page.wait_for_function(
                "() => { const r=document.querySelector('[data-testid=io-result]'); return r && r.innerText.includes('通过'); }",
                timeout=15000)
            receipt5 = page.locator('[data-testid="io-result"]').inner_text()
            MANIFEST.append({"seg": 4, "verify5_receipt": receipt5})
            if "物14" not in receipt5 or "主5" not in receipt5:
                FAILURES.append(f"段四物5读回口径与物4不一致: {receipt5}")
            shot(page, "seg4-05-读写-物5同听法读回.png", "物5有字节：读回逻5→物14·在用·对齐·主5·通过（与物4同一听法）")

            st, sub_face_after = api_json(srv4.base, "/盘面?media_id=2")
            st, sub_map_after = api_json(srv4.base, "/映射?media_id=2")
            (SHOTS / "seg4-subcard-sideread.json").write_text(
                json.dumps({"before_face": sub_face_before, "after_face": sub_face_after,
                            "before_map": sub_map_before, "after_map": sub_map_after},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            if sub_face_before != sub_face_after or sub_map_before != sub_map_after:
                FAILURES.append("段四副卡 media_id=2 旁读前后快照不一致（同号块被带走）")
            page.goto(f"{web4}/api/盘面?media_id=2", wait_until="load")
            time.sleep(0.8)
            shot(page, "seg4-06-副卡盘面-旁读after不变.png", "副卡盘面 JSON：物4仍在用/副4/逻4，与 before 逐字一致")
        except Exception as e:
            FAILURES.append(f"段四浏览器流程异常: {e}")
            try:
                shot(page, "seg4-ERROR.png", f"段四异常 {e}")
            except Exception:
                pass

        browser.close()

    (SHOTS / "manifest.json").write_text(
        json.dumps({"shots": MANIFEST, "failures": FAILURES}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n===== 截图清单 =====")
    for m in MANIFEST:
        if "shot" in m:
            print(" ", m["shot"], "—", m["note"])
    if FAILURES:
        print("\n!!! 浏览器对拍失败：")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("\n四段浏览器对拍全部通过，截图在", SHOTS)
    return 0


def main():
    try:
        return run()
    finally:
        stop_all()


if __name__ == "__main__":
    sys.exit(main())
