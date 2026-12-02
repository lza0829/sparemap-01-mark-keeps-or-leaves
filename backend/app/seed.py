from __future__ import annotations
from app.db import connect, init_schema


def _fill_media(conn, name: str, data_count: int, spare_count: int, active: str, seeded_bad: int | None) -> int:
    conn.execute(
        "INSERT INTO media(name, data_count, spare_count, active, frozen) VALUES (?,?,?,?,?)",
        (name, data_count, spare_count, active, "否"),
    )
    media_id = conn.execute("SELECT id FROM media WHERE name=?", (name,)).fetchone()["id"]
    for phys in range(data_count):
        conn.execute(
            "INSERT INTO blocks(media_id, phys_no, kind, payload, wear, soft_hits) VALUES (?,?,?,?,?,?)",
            (media_id, phys, "在用", f"{name[:1]}{phys}", 0, 0),
        )
        conn.execute(
            "INSERT INTO map_rows(media_id, lba, phys_no, generation, align) VALUES (?,?,?,?,?)",
            (media_id, phys, phys, 1, "对齐"),
        )
    for offset in range(spare_count):
        conn.execute(
            "INSERT INTO blocks(media_id, phys_no, kind, payload, wear, soft_hits) VALUES (?,?,?,?,?,?)",
            (media_id, data_count + offset, "备用", "", 0, 0),
        )
    if seeded_bad is not None:
        spare_phys = data_count
        conn.execute(
            "UPDATE blocks SET kind='已坏', payload=? WHERE media_id=? AND phys_no=?",
            (f"旧样{seeded_bad}", media_id, seeded_bad),
        )
        conn.execute(
            "UPDATE blocks SET kind='在用', payload=? WHERE media_id=? AND phys_no=?",
            (f"迁后{seeded_bad}", media_id, spare_phys),
        )
        conn.execute(
            "UPDATE map_rows SET phys_no=?, generation=2, align='对齐' WHERE media_id=? AND lba=?",
            (spare_phys, media_id, seeded_bad),
        )
        conn.execute(
            "INSERT INTO trail_events(media_id, kind, lba, from_phys, to_phys, detail, at) VALUES (?,?,?,?,?,?,?)",
            (media_id, "迁写", seeded_bad, seeded_bad, spare_phys, "种子迁写", "2026-12-02T00:00:00Z"),
        )
    return media_id


def seed_if_empty() -> None:
    conn = connect()
    try:
        init_schema(conn)
        # 启动对账：旧库里若还有映射对齐挂在已坏块上，按「标坏当下」同一听法即迁，
        # 保证进程拉起后第一次刷新，映射/盘面/坏块列表就一致。
        from app.services.remap import reconcile_bad_maps
        reconcile_bad_maps(conn)
        count = conn.execute("SELECT COUNT(*) AS n FROM media").fetchone()["n"]
        if count:
            conn.commit()
            return
        _fill_media(conn, "主存卡", 12, 4, "是", 2)
        _fill_media(conn, "副卡", 8, 3, "否", None)
        conn.execute(
            "INSERT INTO block_rules(pick, exhausted, soft_limit, scrub, wear_limit) VALUES (?,?,?,?,?)",
            ("最小空闲号", "拒写", 3, "入队擦", 5),
        )
        conn.commit()
    finally:
        conn.close()
