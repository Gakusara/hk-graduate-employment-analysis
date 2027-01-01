from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from .ai import router as ai_router

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = PACKAGE_DIR / "resources" / "employment.db"
STATIC_DIR = PACKAGE_DIR / "static"
DB_PATH_ENV = "ANALYSIS_DB_PATH"


def resolve_db_path(value: str | Path | None = None) -> Path:
    """Return the database path, preferring an explicit value, then the env var."""
    if value is None:
        value = os.environ.get(DB_PATH_ENV) or DEFAULT_DB_PATH
    return Path(value).expanduser().resolve()


class FilterReq(BaseModel):
    year_from: int = Field(2009, ge=2009, le=2024)
    year_to: int = Field(2024, ge=2009, le=2024)
    university_ids: list[int] = Field(default_factory=list)
    level_ids: list[int] = Field(default_factory=list)
    status_ids: list[int] = Field(default_factory=list)
    occupation_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_years(self):
        if self.year_from > self.year_to:
            raise ValueError("year_from must be smaller than year_to")
        return self


class RecordsReq(FilterReq):
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)
    sort_by: Literal["year", "headcount"] = "headcount"
    sort_dir: Literal["asc", "desc"] = "desc"


def build_where(req: FilterReq, use_status: bool = True, use_occ: bool = True) -> tuple[str, list]:
    clauses = ["f.year_id BETWEEN ? AND ?"]
    params: list = [req.year_from, req.year_to]
    mapping = [
        ("f.university_id", req.university_ids),
        ("f.level_id", req.level_ids),
        ("f.status_id", req.status_ids if use_status else []),
        ("f.occupation_id", req.occupation_ids if use_occ else []),
    ]
    for col, vals in mapping:
        if vals:
            clauses.append(f"{col} IN ({','.join('?' for _ in vals)})")
            params.extend(vals)
    return " AND ".join(clauses), params


def check_conflict(conn: sqlite3.Connection, req: FilterReq) -> None:
    if not req.status_ids or not req.occupation_ids:
        return
    ft_id = conn.execute(
        "SELECT status_id FROM dim_employment_status WHERE is_full_time=1"
    ).fetchone()[0]
    non_ft_occ = conn.execute(
        "SELECT occupation_id FROM dim_occupation WHERE is_non_ft=1"
    ).fetchone()[0]
    if ft_id not in req.status_ids and any(o != non_ft_occ for o in req.occupation_ids):
        raise HTTPException(422, "Filter Conflict")


SORT_WHITELIST = {"year": "f.year_id", "headcount": "f.headcount"}


def add_share_pct(rows: list[dict], total: int) -> None:
    for row in rows:
        row["share_pct"] = (
            round(100.0 * row["headcount"] / total, 2) if total else None
        )


def create_app(db_path: str | Path | None = None) -> FastAPI:
    """Build the API application, bundling the static frontend and a read-only DB."""
    resolved_db = resolve_db_path(db_path)
    if not resolved_db.is_file():
        raise FileNotFoundError(
            f"Database not found: {resolved_db}. "
            f"Run `analysis-etl` or pass --db / set {DB_PATH_ENV}."
        )

    @contextmanager
    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(f"{resolved_db.as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA temp_store = MEMORY;")
        try:
            yield conn
        finally:
            conn.close()

    app = FastAPI(title="Graduate Employment API", version="1.0.0")

    @app.get("/api/v1/dimensions")
    def api_dimensions():
        with get_conn() as conn:
            return {
                "years": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM dim_academic_year ORDER BY year_id"
                    )
                ],
                "universities": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM dim_university ORDER BY university_id"
                    )
                ],
                "levels": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM dim_study_level ORDER BY level_id"
                    )
                ],
                "statuses": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM dim_employment_status ORDER BY status_id"
                    )
                ],
                "occupations": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM dim_occupation ORDER BY occupation_id"
                    )
                ],
            }

    @app.post("/api/v1/records")
    def api_records(req: RecordsReq):
        with get_conn() as conn:
            check_conflict(conn, req)
            where_sql, params = build_where(req)
            order_col = SORT_WHITELIST[req.sort_by]
            order_dir = "ASC" if req.sort_dir == "asc" else "DESC"
            sql = f"""
                SELECT y.academic_year, u.name_en AS university, l.name_en AS level,
                       s.name_en AS status, o.name_en AS occupation, f.headcount
                FROM fact_graduate_employment f
                JOIN dim_academic_year y ON y.year_id = f.year_id
                JOIN dim_university u ON u.university_id = f.university_id
                JOIN dim_study_level l ON l.level_id = f.level_id
                JOIN dim_employment_status s ON s.status_id = f.status_id
                JOIN dim_occupation o ON o.occupation_id = f.occupation_id
                WHERE {where_sql}
                ORDER BY {order_col} {order_dir}
                LIMIT ? OFFSET ?
            """
            full_params = [*params, req.page_size, (req.page - 1) * req.page_size]
            items = [dict(r) for r in conn.execute(sql, full_params)]
            total = conn.execute(
                f"SELECT COUNT(*) FROM fact_graduate_employment f WHERE {where_sql}",
                params,
            ).fetchone()[0]
            return {"total_rows": total, "items": items}

    @app.post("/api/v1/stats/summary")
    def stats_summary(req: FilterReq):
        with get_conn() as conn:
            check_conflict(conn, req)
            where_sql, params = build_where(req)
            sql = f"""
                SELECT COALESCE(SUM(f.headcount), 0) AS total_headcount,
                       COUNT(DISTINCT f.university_id) AS university_count,
                       COUNT(DISTINCT f.year_id)       AS year_count,
                       COUNT(DISTINCT f.occupation_id) AS occupation_count,
                       COUNT(*)                        AS record_count
                FROM fact_graduate_employment f
                WHERE {where_sql}
            """
            return dict(conn.execute(sql, params).fetchone())

    @app.post("/api/v1/stats/by-university")
    def stats_by_university(req: FilterReq, limit: int = 20):
        with get_conn() as conn:
            check_conflict(conn, req)
            where_sql, params = build_where(req)
            sql = f"""
                SELECT u.university_id, u.name_en AS university,
                       SUM(f.headcount) AS headcount
                FROM fact_graduate_employment f
                JOIN dim_university u ON u.university_id = f.university_id
                WHERE {where_sql}
                GROUP BY u.university_id
                ORDER BY headcount DESC
                LIMIT ?
            """
            items = [dict(r) for r in conn.execute(sql, [*params, limit])]
            total = conn.execute(
                f"""SELECT COALESCE(SUM(f.headcount), 0)
                    FROM fact_graduate_employment f
                    WHERE {where_sql}""",
                params,
            ).fetchone()[0]
            add_share_pct(items, total)
            return {"items": items, "total": total}

    @app.post("/api/v1/stats/by-occupation")
    def stats_by_occupation(req: FilterReq, limit: int = 20):
        with get_conn() as conn:
            where_sql, params = build_where(req, use_occ=False)
            sql = f"""
                SELECT o.occupation_id, o.name_en AS occupation,
                       SUM(f.headcount) AS headcount
                FROM fact_graduate_employment f
                JOIN dim_occupation o ON o.occupation_id = f.occupation_id
                WHERE {where_sql}
                GROUP BY o.occupation_id
                ORDER BY headcount DESC
                LIMIT ?
            """
            items = [dict(r) for r in conn.execute(sql, [*params, limit])]
            total = conn.execute(
                f"""SELECT COALESCE(SUM(f.headcount), 0)
                    FROM fact_graduate_employment f
                    WHERE {where_sql}""",
                params,
            ).fetchone()[0]
            add_share_pct(items, total)
            return {"items": items, "total": total}

    @app.post("/api/v1/stats/by-status")
    def stats_by_status(req: FilterReq):
        with get_conn() as conn:
            where_sql, params = build_where(req, use_status=False)
            sql = f"""
                SELECT s.status_id, s.name_en AS status,
                       SUM(f.headcount) AS headcount
                FROM fact_graduate_employment f
                JOIN dim_employment_status s ON s.status_id = f.status_id
                WHERE {where_sql}
                GROUP BY s.status_id
                ORDER BY headcount DESC
            """
            rows = [dict(r) for r in conn.execute(sql, params)]
            total = sum(r["headcount"] for r in rows)
            add_share_pct(rows, total)
            return {"items": rows, "total": total}

    @app.post("/api/v1/stats/trend")
    def stats_trend(req: FilterReq):
        with get_conn() as conn:
            check_conflict(conn, req)
            where_sql, params = build_where(req)
            sql = f"""
                WITH filtered AS (
                    SELECT f.year_id, SUM(f.headcount) AS headcount
                    FROM fact_graduate_employment f
                    WHERE {where_sql}
                    GROUP BY f.year_id
                ),
                year_spine AS (
                    SELECT year_id, academic_year
                    FROM dim_academic_year
                    WHERE year_id BETWEEN ? AND ?
                )
                SELECT ys.year_id, ys.academic_year,
                       COALESCE(flt.headcount, 0) AS headcount
                FROM year_spine ys
                LEFT JOIN filtered flt ON flt.year_id = ys.year_id
                ORDER BY ys.year_id
            """
            rows = [
                dict(r)
                for r in conn.execute(
                    sql, [*params, req.year_from, req.year_to]
                )
            ]
            for i, r in enumerate(rows):
                prev = rows[i - 1]["headcount"] if i > 0 else 0
                r["yoy_pct"] = (
                    round(100.0 * (r["headcount"] - prev) / prev, 2)
                    if prev
                    else None
                )
            return {"items": rows}

    @app.post("/api/v1/stats/by-year-status")
    def stats_by_year_status(req: FilterReq):
        with get_conn() as conn:
            where_sql, params = build_where(req, use_status=False)
            sql = f"""
                SELECT y.academic_year, s.name_en AS status,
                       SUM(f.headcount) AS headcount
                FROM fact_graduate_employment f
                JOIN dim_academic_year y ON y.year_id = f.year_id
                JOIN dim_employment_status s ON s.status_id = f.status_id
                WHERE {where_sql}
                GROUP BY y.year_id, s.status_id
                ORDER BY y.year_id, s.status_id
            """
            rows = [dict(r) for r in conn.execute(sql, params)]
            year_totals: dict[str, int] = {}
            for row in rows:
                year = row["academic_year"]
                year_totals[year] = year_totals.get(year, 0) + row["headcount"]
            for row in rows:
                total = year_totals[row["academic_year"]]
                row["share_pct"] = (
                    round(100.0 * row["headcount"] / total, 2) if total else None
                )
            return {"items": rows}

    app.include_router(ai_router)

    app.mount(
        "/",
        StaticFiles(directory=STATIC_DIR, html=True),
        name="static",
    )
    return app


app = create_app()
