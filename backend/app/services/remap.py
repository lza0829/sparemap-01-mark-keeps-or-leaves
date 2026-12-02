from __future__ import annotations

import os

from fastapi import HTTPException
from app.services.common import now_iso, row_dict

# 标坏听法（系统固定只听一种）：听「标坏这一下」。
# 标坏事务内映射必须立刻离开已坏物理块，改指空闲备块并携走旧字节；
# 标完不写，映射页 / 盘面 / 坏块列表就必须同屏一致。
LISTEN_AT_MARK = "标坏当下"
# 半截标坏水位：演练/断言用故障点，掐在「坏块已标、备块已占、映射改到一半」。
WATERMARK_MARK_HALF_1 = "标坏半1"
_WATERMARK_ALIASES = {
    "mark_bad_half_1": WATERMARK_MARK_HALF_1,
    "mark-bad-half-1": WATERMARK_MARK_HALF_1,
    "half1": WATERMARK_MARK_HALF_1,
}


def watermark_of(fault: str | None) -> str | None:
    """请求体 fault 或环境 SPAREMAP_FAULT 给定的水位名；支持英文别名。"""
    raw = (fault or os.environ.get("SPAREMAP_FAULT") or "").strip()
    if not raw:
        return None
    return _WATERMARK_ALIASES.get(raw, raw)


def rules_one(conn):
    row = conn.execute("SELECT * FROM block_rules ORDER BY id LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(500, "块规未初始化")
    return row


def media_one(conn):
    row = conn.execute("SELECT * FROM media WHERE active='是' ORDER BY id LIMIT 1").fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM media ORDER BY id LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(404, "还没有介质")
    return row


def media_of(conn, media_id: int | None):
    """默认取当前主卡；显式 media_id 用于副卡同号块旁读。"""
    if media_id is None:
        return media_one(conn)
    row = conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "介质不在")
    return row


def list_media(conn) -> list[dict]:
    return [row_dict(r) for r in conn.execute("SELECT * FROM media ORDER BY id").fetchall()]


def set_active(conn, media_id: int) -> dict:
    row = conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "介质不在")
    conn.execute("UPDATE media SET active='否'")
    conn.execute("UPDATE media SET active='是' WHERE id=?", (media_id,))
    return row_dict(conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone())


def retire_media(conn, media_id: int) -> dict:
    row = conn.execute("SELECT * FROM media WHERE id=?", (media_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "介质不在")
    inflight = conn.execute(
        "SELECT COUNT(*) AS n FROM map_rows WHERE media_id=? AND align='错位'",
        (media_id,),
    ).fetchone()["n"]
    residual = conn.execute(
        "SELECT COUNT(*) AS n FROM blocks WHERE media_id=? AND kind='残留'",
        (media_id,),
    ).fetchone()["n"]
    if inflight or residual:
        raise HTTPException(409, "还有错位或残留，不能撤卡")
    if row["active"] == "是":
        other = conn.execute(
            "SELECT id FROM media WHERE id<>? ORDER BY id LIMIT 1",
            (media_id,),
        ).fetchone()
        if other is None:
            raise HTTPException(409, "最后一张卡不能撤")
        conn.execute("UPDATE media SET active='否' WHERE id=?", (media_id,))
        conn.execute("UPDATE media SET active='是' WHERE id=?", (other["id"],))
    conn.execute("DELETE FROM verify_proj WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM erase_jobs WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM trail_events WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM io_log WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM map_rows WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM blocks WHERE media_id=?", (media_id,))
    conn.execute("DELETE FROM media WHERE id=?", (media_id,))
    return {"id": media_id, "result": "已撤"}


def map_of(conn, media_id: int, lba: int):
    return conn.execute(
        "SELECT * FROM map_rows WHERE media_id=? AND lba=?",
        (media_id, lba),
    ).fetchone()


def block_at(conn, media_id: int, phys_no: int):
    return conn.execute(
        "SELECT * FROM blocks WHERE media_id=? AND phys_no=?",
        (media_id, phys_no),
    ).fetchone()


def pick_spare(conn, media_id: int):
    rules = rules_one(conn)
    order = "ASC" if rules["pick"] == "最小空闲号" else "DESC"
    return conn.execute(
        f"SELECT * FROM blocks WHERE media_id=? AND kind='备用' ORDER BY phys_no {order} LIMIT 1",
        (media_id,),
    ).fetchone()


def _log(conn, media_id: int, op: str, lba: int, phys_no, payload: str, result: str) -> None:
    conn.execute(
        "INSERT INTO io_log(media_id, op, lba, phys_no, payload, result, at) VALUES (?,?,?,?,?,?,?)",
        (media_id, op, lba, phys_no, payload, result, now_iso()),
    )


def _trail(conn, media_id: int, kind: str, lba, from_phys, to_phys, detail: str) -> None:
    conn.execute(
        "INSERT INTO trail_events(media_id, kind, lba, from_phys, to_phys, detail, at) VALUES (?,?,?,?,?,?,?)",
        (media_id, kind, lba, from_phys, to_phys, detail, now_iso()),
    )


def _proj(conn, media_id: int, kind: str, ref_id, projection: str) -> None:
    conn.execute(
        "INSERT INTO verify_proj(media_id, kind, ref_id, projection, at) VALUES (?,?,?,?,?)",
        (media_id, kind, ref_id, projection, now_iso()),
    )


def _queue_erase(conn, media_id: int, phys_no: int) -> None:
    rules = rules_one(conn)
    if rules["scrub"] == "立刻擦":
        conn.execute(
            "UPDATE blocks SET kind='备用', payload='', soft_hits=0, wear=wear+1 WHERE media_id=? AND phys_no=?",
            (media_id, phys_no),
        )
        conn.execute(
            "INSERT INTO erase_jobs(media_id, phys_no, state, at) VALUES (?,?,?,?)",
            (media_id, phys_no, "已擦", now_iso()),
        )
        _trail(conn, media_id, "擦除", None, phys_no, phys_no, "立刻擦")
    else:
        conn.execute(
            "INSERT INTO erase_jobs(media_id, phys_no, state, at) VALUES (?,?,?,?)",
            (media_id, phys_no, "待擦", now_iso()),
        )
        _trail(conn, media_id, "擦除", None, phys_no, None, "入队")


def read_view(conn, lba: int) -> dict:
    media = media_one(conn)
    mapped = map_of(conn, media["id"], lba)
    block = block_at(conn, media["id"], mapped["phys_no"])
    return {
        "media_id": media["id"],
        "lba": lba,
        "phys_no": mapped["phys_no"],
        "generation": mapped["generation"],
        "align": mapped["align"],
        "kind": block["kind"],
        "payload": block["payload"],
        "wear": block["wear"],
        "soft_hits": block["soft_hits"],
    }


def read_lba(conn, lba: int, soft: bool = False) -> dict:
    media = media_one(conn)
    mapped = map_of(conn, media["id"], lba)
    if mapped is None:
        raise HTTPException(404, "逻辑号不在盘上")
    block = block_at(conn, media["id"], mapped["phys_no"])
    if soft and block is not None and block["kind"] != "已坏":
        soft_hits = block["soft_hits"] + 1
        conn.execute("UPDATE blocks SET soft_hits=? WHERE id=?", (soft_hits, block["id"]))
        limit = rules_one(conn)["soft_limit"]
        if soft_hits >= limit:
            conn.execute("UPDATE blocks SET kind='已坏' WHERE id=?", (block["id"],))
            # 软错转硬与坏块页标坏同一听法：这一拍映射立刻迁离，不把坏块留成对齐落点
            moves = _eager_move_map_off_bad(
                conn, media, block,
                trail_kind="软错转硬",
                detail=f"累计软错{soft_hits}转硬·听标坏当下即迁",
            )
            landing = moves[0]["to_phys"] if moves else block["phys_no"]
            _log(conn, media["id"], "读", lba, landing, block["payload"], "软错转硬即迁")
            return read_view(conn, lba)
        _log(conn, media["id"], "读", lba, block["phys_no"], block["payload"], f"软错{soft_hits}")
        return {**read_view(conn, lba), "soft_hits": soft_hits, "result": "软错"}
    if block is not None and block["kind"] == "已坏":
        # 听标坏当下：正常账里映射不可能仍对齐挂在已坏块上。
        # 若真出现撕裂，拒绝把已坏块上的旧字节当有效读出糊弄过去。
        raise HTTPException(
            409,
            f"逻{lba}仍挂在已坏物{mapped['phys_no']}上，违背「标坏当下即迁」，拒绝把坏块旧字节当读出",
        )
    _log(conn, media["id"], "读", lba, mapped["phys_no"], block["payload"] if block else "", "读出")
    return read_view(conn, lba)


def write_lba(conn, lba: int, payload: str, cut: bool) -> dict:
    media = media_one(conn)
    if media["frozen"] == "是" and not cut:
        mapped = map_of(conn, media["id"], lba)
        block = block_at(conn, media["id"], mapped["phys_no"]) if mapped else None
        if block and block["kind"] == "已坏":
            raise HTTPException(409, "映射已冻结，拒迁")
    mapped = map_of(conn, media["id"], lba)
    if mapped is None:
        raise HTTPException(404, "逻辑号不在盘上")
    block = block_at(conn, media["id"], mapped["phys_no"])
    if block is None:
        raise HTTPException(404, "映射指向的物理块不在")
    rules = rules_one(conn)
    wear_force = block["wear"] >= rules["wear_limit"] and block["kind"] == "在用"
    need_move = cut or block["kind"] == "已坏" or wear_force
    if need_move:
        spare = pick_spare(conn, media["id"])
        if spare is None:
            if rules["exhausted"] == "挤掉最大逻辑号" and not cut:
                victim = conn.execute(
                    "SELECT * FROM map_rows WHERE media_id=? ORDER BY lba DESC LIMIT 1",
                    (media["id"],),
                ).fetchone()
                if victim and victim["lba"] != lba:
                    vblock = block_at(conn, media["id"], victim["phys_no"])
                    conn.execute(
                        "UPDATE blocks SET kind='备用', payload='', soft_hits=0 WHERE id=?",
                        (vblock["id"],),
                    )
                    conn.execute("DELETE FROM map_rows WHERE id=?", (victim["id"],))
                    _trail(conn, media["id"], "挤号", victim["lba"], victim["phys_no"], None, "耗尽挤号")
                    spare = pick_spare(conn, media["id"])
            if spare is None:
                _log(conn, media["id"], "写", lba, block["phys_no"], payload, "备块已尽")
                raise HTTPException(409, "备块已尽，映射未改")
        old_phys = block["phys_no"]
        if cut:
            conn.execute("UPDATE blocks SET payload=? WHERE id=?", (payload, block["id"]))
            if block["kind"] == "在用":
                conn.execute("UPDATE blocks SET kind='残留' WHERE id=?", (block["id"],))
            conn.execute(
                "UPDATE blocks SET kind='落空', payload='' WHERE id=?",
                (spare["id"],),
            )
            conn.execute(
                "UPDATE map_rows SET phys_no=?, generation=generation+1, align='错位' WHERE id=?",
                (spare["phys_no"], mapped["id"]),
            )
            _log(conn, media["id"], "写", lba, spare["phys_no"], payload, "半截")
            _trail(conn, media["id"], "半截", lba, old_phys, spare["phys_no"], "映射指空")
            _proj(conn, media["id"], "半截", lba, f"物{old_phys}有字节·物{spare['phys_no']}空")
            if block["kind"] in ("在用", "残留", "已坏"):
                _queue_erase(conn, media["id"], old_phys)
        else:
            conn.execute(
                "UPDATE blocks SET kind='在用', payload=?, wear=wear+1, soft_hits=0 WHERE id=?",
                (payload, spare["id"]),
            )
            if block["kind"] == "在用":
                conn.execute("UPDATE blocks SET kind='残留' WHERE id=?", (block["id"],))
                _queue_erase(conn, media["id"], old_phys)
            elif block["kind"] == "已坏":
                pass
            conn.execute(
                "UPDATE map_rows SET phys_no=?, generation=generation+1, align='对齐' WHERE id=?",
                (spare["phys_no"], mapped["id"]),
            )
            why = "磨损先迁" if wear_force and block["kind"] != "已坏" else "迁写"
            _log(conn, media["id"], "写", lba, spare["phys_no"], payload, why)
            _trail(conn, media["id"], why, lba, old_phys, spare["phys_no"], payload)
            _proj(conn, media["id"], "映射", lba, f"逻{lba}→物{spare['phys_no']}")
    else:
        conn.execute(
            "UPDATE blocks SET kind='在用', payload=?, wear=wear+1 WHERE id=?",
            (payload, block["id"]),
        )
        conn.execute("UPDATE map_rows SET align='对齐' WHERE id=?", (mapped["id"],))
        _log(conn, media["id"], "写", lba, block["phys_no"], payload, "直写")
    return read_view(conn, lba)


def verify_readback(conn, lba: int) -> dict:
    view = read_lba(conn, lba, soft=False)
    media = media_one(conn)
    ok = view["align"] == "对齐" and view["payload"] != ""
    _proj(conn, media["id"], "读回", lba, "通过" if ok else "失败")
    if not ok and view["align"] == "错位":
        return {**view, "verify": "失败"}
    return {**view, "verify": "通过" if ok else "失败"}


def _eager_move_map_off_bad(
    conn,
    media,
    bad_block,
    *,
    trail_kind: str,
    detail: str,
    fault: str | None = None,
) -> list[dict]:
    """在当前事务内，把所有指向 bad_block 物理号的映射立刻改指空闲备块。

    固定听「标坏当下」：坏块状态与映射迁移同事务完成；备块携走坏块旧字节，
    映射改回「对齐」、代次 +1。水位 WATERMARK_MARK_HALF_1 在映射 UPDATE 前
    抛出，外层 db() 上下文回滚整拍（坏块列表与映射同回标前）。
    """
    media_id = media["id"]
    phys = bad_block["phys_no"]
    hung = conn.execute(
        "SELECT * FROM map_rows WHERE media_id=? AND phys_no=? ORDER BY lba",
        (media_id, phys),
    ).fetchall()
    moves: list[dict] = []
    for mapped in hung:
        spare = pick_spare(conn, media_id)
        if spare is None:
            raise HTTPException(
                409,
                f"物{phys}已坏且挂着逻{mapped['lba']}，但没有空闲备块可迁；标坏整拍回滚，映射仍指物{phys}",
            )
        # 占备块并把旧字节携走（标坏这一拍不写新字节，数据靠这一步保全）
        conn.execute(
            "UPDATE blocks SET kind='在用', payload=?, soft_hits=0 WHERE id=?",
            (bad_block["payload"], spare["id"]),
        )
        # 水位标坏半1：掐在映射改到一半（坏块已标、备块已占，映射尚未改）
        if watermark_of(fault) == WATERMARK_MARK_HALF_1:
            raise HTTPException(
                500,
                f"水位{WATERMARK_MARK_HALF_1}：映射改到一半，主动失败；事务回滚标前",
            )
        conn.execute(
            "UPDATE map_rows SET phys_no=?, generation=generation+1, align='对齐' WHERE id=?",
            (spare["phys_no"], mapped["id"]),
        )
        note = f"{detail}·逻{mapped['lba']} 物{phys}→物{spare['phys_no']}·携字节{bad_block['payload'] or '空'}"
        _trail(conn, media_id, trail_kind, mapped["lba"], phys, spare["phys_no"], note)
        _proj(conn, media_id, "映射", mapped["lba"], f"逻{mapped['lba']}→物{spare['phys_no']}（{detail}）")
        moves.append({
            "lba": mapped["lba"],
            "from_phys": phys,
            "to_phys": spare["phys_no"],
            "generation": mapped["generation"] + 1,
            "align": "对齐",
            "carried_payload": bad_block["payload"],
        })
    return moves


def mark_bad(conn, phys_no: int, fault: str | None = None) -> dict:
    """坏块页标坏：同一事务内 ① blocks 置已坏 ② 挂在该物理号上的映射立刻迁离。

    听标坏当下：标完不写，映射页 / 盘面 / 坏块列表就必须一致——
    物N=已坏且无映射挂接，逻辑号改指一块空闲备块（对齐、代次+1、携走字节）。
    只操作当前主卡；副卡同号块不受影响。
    """
    media = media_one(conn)
    block = block_at(conn, media["id"], phys_no)
    if block is None:
        raise HTTPException(404, "物理块不在")
    if block["kind"] == "已坏":
        raise HTTPException(409, "这块已经是坏块")
    hung = conn.execute(
        "SELECT * FROM map_rows WHERE media_id=? AND phys_no=?",
        (media["id"], phys_no),
    ).fetchall()
    if hung and pick_spare(conn, media["id"]) is None:
        # 没有落点就不允许把块标坏：直接报错，事务不产生改动
        raise HTTPException(409, f"物{phys_no}挂着逻辑号且无空闲备块，标坏被拒，映射仍指物{phys_no}")

    conn.execute("UPDATE blocks SET kind='已坏' WHERE id=?", (block["id"],))
    moves = _eager_move_map_off_bad(
        conn, media, block,
        trail_kind="标坏",
        detail=f"标成已坏(软错{block['soft_hits']})·听标坏当下即迁",
        fault=fault,
    )
    if not moves:
        # 该物理块本来就没有映射挂接（如备用块被直接标坏），只留标坏迹
        _trail(conn, media["id"], "标坏", None, phys_no, None, f"标成已坏·软错{block['soft_hits']}")
    result = row_dict(block_at(conn, media["id"], phys_no))
    result["听法"] = LISTEN_AT_MARK
    result["迁移"] = moves
    return result


def reconcile_bad_maps(conn) -> list[dict]:
    """启动对账：旧库中若仍有映射挂在 kind='已坏' 的块上，按同一听法立刻补迁，
    保证进程拉起后第一次刷新映射/盘面/坏块列表一致。幂等。"""
    repaired: list[dict] = []
    for media in list_media(conn):
        hung = conn.execute(
            "SELECT m.* FROM map_rows m "
            "JOIN blocks b ON b.media_id=m.media_id AND b.phys_no=m.phys_no "
            "WHERE m.media_id=? AND b.kind='已坏' ORDER BY m.lba",
            (media["id"],),
        ).fetchall()
        for mapped in hung:
            bad = block_at(conn, media["id"], mapped["phys_no"])
            spare = pick_spare(conn, media["id"])
            if spare is None:
                # 无备可迁：至少摘掉「对齐」，交在途/核读暴露，绝不继续假装对齐落点
                conn.execute("UPDATE map_rows SET align='错位' WHERE id=?", (mapped["id"],))
                _trail(conn, media["id"], "启动对账", mapped["lba"], mapped["phys_no"], None,
                       "旧库已坏仍挂但无空闲备块，摘对齐暴露")
                repaired.append({"media_id": media["id"], "lba": mapped["lba"],
                                 "from_phys": mapped["phys_no"], "to_phys": None, "action": "摘对齐"})
                continue
            conn.execute(
                "UPDATE blocks SET kind='在用', payload=?, soft_hits=0 WHERE id=?",
                (bad["payload"], spare["id"]),
            )
            conn.execute(
                "UPDATE map_rows SET phys_no=?, generation=generation+1, align='对齐' WHERE id=?",
                (spare["phys_no"], mapped["id"]),
            )
            _trail(conn, media["id"], "启动补迁", mapped["lba"], mapped["phys_no"], spare["phys_no"],
                   f"旧库对齐挂坏·启动第一次刷新前即迁·携字节{bad['payload'] or '空'}")
            _proj(conn, media["id"], "映射", mapped["lba"],
                  f"逻{mapped['lba']}→物{spare['phys_no']}（启动补迁）")
            repaired.append({"media_id": media["id"], "lba": mapped["lba"],
                             "from_phys": mapped["phys_no"], "to_phys": spare["phys_no"], "action": "即迁"})
    return repaired


def clear_soft(conn, phys_no: int) -> dict:
    media = media_one(conn)
    block = block_at(conn, media["id"], phys_no)
    if block is None:
        raise HTTPException(404, "物理块不在")
    conn.execute("UPDATE blocks SET soft_hits=0 WHERE id=?", (block["id"],))
    _trail(conn, media["id"], "软错清零", None, phys_no, None, "")
    return row_dict(block_at(conn, media["id"], phys_no))


def set_frozen(conn, frozen: bool) -> dict:
    media = media_one(conn)
    conn.execute(
        "UPDATE media SET frozen=? WHERE id=?",
        ("是" if frozen else "否", media["id"]),
    )
    return row_dict(conn.execute("SELECT * FROM media WHERE id=?", (media["id"],)).fetchone())


def face(conn, media_id: int | None = None) -> list[dict]:
    media = media_of(conn, media_id)
    blocks = conn.execute(
        "SELECT * FROM blocks WHERE media_id=? ORDER BY phys_no",
        (media["id"],),
    ).fetchall()
    maps = conn.execute(
        "SELECT lba, phys_no, align, generation FROM map_rows WHERE media_id=?",
        (media["id"],),
    ).fetchall()
    by_phys = {m["phys_no"]: m for m in maps}
    out = []
    for block in blocks:
        pointed = by_phys.get(block["phys_no"])
        out.append({
            "phys_no": block["phys_no"],
            "kind": block["kind"],
            "payload": block["payload"],
            "wear": block["wear"],
            "soft_hits": block["soft_hits"],
            "lba": pointed["lba"] if pointed else None,
            "align": pointed["align"] if pointed else "",
            "generation": pointed["generation"] if pointed else None,
        })
    return out


def list_bad(conn, media_id: int | None = None) -> list[dict]:
    media = media_of(conn, media_id)
    rows = conn.execute(
        "SELECT * FROM blocks WHERE media_id=? AND kind='已坏' ORDER BY phys_no",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def list_spare(conn) -> list[dict]:
    media = media_one(conn)
    rows = conn.execute(
        "SELECT * FROM blocks WHERE media_id=? AND kind IN ('备用','落空') ORDER BY phys_no",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def list_map(conn, media_id: int | None = None) -> list[dict]:
    media = media_of(conn, media_id)
    rows = conn.execute(
        "SELECT * FROM map_rows WHERE media_id=? ORDER BY lba",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def list_inflight(conn) -> list[dict]:
    media = media_one(conn)
    rows = conn.execute(
        "SELECT * FROM map_rows WHERE media_id=? AND align='错位' ORDER BY lba",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def list_wear(conn) -> list[dict]:
    media = media_one(conn)
    rows = conn.execute(
        "SELECT phys_no, kind, wear, soft_hits, payload FROM blocks WHERE media_id=? ORDER BY wear DESC, phys_no",
        (media["id"],),
    ).fetchall()
    limit = rules_one(conn)["wear_limit"]
    return [{**row_dict(r), "wear_limit": limit} for r in rows]


def list_erase(conn) -> list[dict]:
    media = media_one(conn)
    rows = conn.execute(
        "SELECT * FROM erase_jobs WHERE media_id=? ORDER BY id DESC LIMIT 80",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def run_erase(conn, job_id: int) -> dict:
    media = media_one(conn)
    job = conn.execute(
        "SELECT * FROM erase_jobs WHERE id=? AND media_id=?",
        (job_id, media["id"]),
    ).fetchone()
    if job is None:
        raise HTTPException(404, "擦除行不在")
    if job["state"] != "待擦":
        raise HTTPException(409, "不是待擦")
    conn.execute(
        "UPDATE blocks SET kind='备用', payload='', soft_hits=0, wear=wear+1 WHERE media_id=? AND phys_no=?",
        (media["id"], job["phys_no"]),
    )
    conn.execute("UPDATE erase_jobs SET state='已擦', at=? WHERE id=?", (now_iso(), job_id))
    _trail(conn, media["id"], "擦除", None, job["phys_no"], job["phys_no"], "出队擦完")
    return row_dict(conn.execute("SELECT * FROM erase_jobs WHERE id=?", (job_id,)).fetchone())


def list_trail(conn) -> list[dict]:
    media = media_one(conn)
    rows = conn.execute(
        "SELECT * FROM trail_events WHERE media_id=? ORDER BY id DESC LIMIT 80",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def list_verify(conn) -> list[dict]:
    media = media_one(conn)
    rows = conn.execute(
        "SELECT * FROM verify_proj WHERE media_id=? ORDER BY id DESC LIMIT 80",
        (media["id"],),
    ).fetchall()
    return [row_dict(r) for r in rows]


def refresh_verify(conn) -> list[dict]:
    media = media_one(conn)
    maps = list_map(conn)
    for row in maps:
        block = block_at(conn, media["id"], row["phys_no"])
        payload = block["payload"] if block else ""
        note = f"物{row['phys_no']}·{row['align']}·{payload or '空'}"
        _proj(conn, media["id"], "册面", row["lba"], note)
    return list_verify(conn)
