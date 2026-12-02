from __future__ import annotations
from pydantic import BaseModel, Field
from fastapi import APIRouter, Query
from app.db import db
from app.services.remap import clear_soft, list_bad, list_spare, mark_bad

router = APIRouter()


class MarkIn(BaseModel):
    phys_no: int = Field(ge=0)
    # 演练/断言水位：传 "标坏半1"（或 mark_bad_half_1）在映射改到一半时主动失败回滚。
    # 正常前端不发此字段；也可用环境变量 SPAREMAP_FAULT 注入同一水位。
    fault: str | None = None


@router.get("/坏块")
def bad_blocks(media_id: int | None = Query(default=None)):
    with db() as conn:
        return list_bad(conn, media_id)


@router.post("/坏块/标记")
def mark(body: MarkIn):
    with db() as conn:
        return mark_bad(conn, body.phys_no, fault=body.fault)


@router.post("/坏块/软错清零")
def soft_clear(body: MarkIn):
    with db() as conn:
        return clear_soft(conn, body.phys_no)


@router.get("/备块")
def spare_blocks():
    with db() as conn:
        return list_spare(conn)
