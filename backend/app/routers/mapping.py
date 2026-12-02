from __future__ import annotations
from fastapi import APIRouter, Query
from app.db import db
from app.services.remap import list_inflight, list_map

router = APIRouter()


@router.get("/映射")
def maps(media_id: int | None = Query(default=None)):
    with db() as conn:
        return list_map(conn, media_id)


@router.get("/在途")
def inflight():
    with db() as conn:
        return list_inflight(conn)
