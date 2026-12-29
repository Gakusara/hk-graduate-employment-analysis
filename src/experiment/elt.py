"""Build the SQLite database from the bundled raw CSV."""

from __future__ import annotations

import argparse
import csv
import sqlite3
from collections.abc import Sequence
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CSV_PATH = (
    PACKAGE_DIR
    / "resources"
    / "raw"
    / "Graduate_Employment_Situation_Chi_Eng_geotagging_converted.csv"
)
DEFAULT_DB_PATH = PACKAGE_DIR / "resources" / "employment.db"

UNSPECIFIED_OCCS = {
    "Workers not reporting any occupation",
    "Workers reporting occupations unidentifiable or inadequately described",
    "Occupations not elsewhere classified",
}

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
DROP TABLE IF EXISTS fact_graduate_employment;
DROP TABLE IF EXISTS dim_occupation;
DROP TABLE IF EXISTS dim_employment_status;
DROP TABLE IF EXISTS dim_study_level;
DROP TABLE IF EXISTS dim_university;
DROP TABLE IF EXISTS dim_academic_year;

CREATE TABLE dim_academic_year (
    year_id       INTEGER PRIMARY KEY,
    academic_year TEXT NOT NULL UNIQUE
);
CREATE TABLE dim_university (
    university_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name_en       TEXT NOT NULL UNIQUE,
    name_tc       TEXT NOT NULL UNIQUE,
    latitude      REAL NOT NULL,
    longitude     REAL NOT NULL
);
CREATE TABLE dim_study_level (
    level_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name_en       TEXT NOT NULL UNIQUE,
    name_tc       TEXT NOT NULL UNIQUE
);
CREATE TABLE dim_employment_status (
    status_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name_en       TEXT NOT NULL UNIQUE,
    name_tc       TEXT NOT NULL UNIQUE,
    is_full_time  INTEGER NOT NULL       -- 1=Full-time,0=Not Full-time
);
CREATE TABLE dim_occupation (
    occupation_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    name_en        TEXT NOT NULL UNIQUE,
    name_tc        TEXT NOT NULL UNIQUE,
    is_non_ft      INTEGER NOT NULL,     -- 1=Not in Full-time Employment
    is_unspecified INTEGER NOT NULL,     -- 1=Unspecified Occupation
    is_unreported  INTEGER NOT NULL      -- 1=Occupation Not Reported
);
CREATE TABLE fact_graduate_employment (
    fact_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    year_id       INTEGER NOT NULL REFERENCES dim_academic_year(year_id),
    university_id INTEGER NOT NULL REFERENCES dim_university(university_id),
    level_id      INTEGER NOT NULL REFERENCES dim_study_level(level_id),
    status_id     INTEGER NOT NULL REFERENCES dim_employment_status(status_id),
    occupation_id INTEGER NOT NULL REFERENCES dim_occupation(occupation_id),
    headcount     INTEGER NOT NULL CHECK (headcount > 0),
    UNIQUE (year_id, university_id, level_id, status_id, occupation_id)
);

CREATE INDEX idx_status_year_occ_cov
    ON fact_graduate_employment (status_id, year_id, occupation_id, university_id, level_id, headcount);
CREATE INDEX idx_occ_year_cov
    ON fact_graduate_employment (occupation_id, year_id, university_id, level_id, status_id, headcount);
"""


def build_db(
    csv_path: str | Path = DEFAULT_CSV_PATH,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[int, int]:
    """Rebuild the SQLite database and return (fact row count, total headcount)."""
    csv_path = Path(csv_path)
    db_path = Path(db_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL)

    year_map, uni_map, level_map, status_map, occ_map = {}, {}, {}, {}, {}

    with conn:
        for r in rows:
            y = r["Academic_Year"]
            if y not in year_map:
                yid = int(y.split("/")[0])
                conn.execute(
                    "INSERT INTO dim_academic_year (year_id, academic_year) VALUES (?, ?)",
                    (yid, y),
                )
                year_map[y] = yid

            u_en = r["University_EN"]
            if u_en not in uni_map:
                cur = conn.execute(
                    "INSERT INTO dim_university (name_en, name_tc, latitude, longitude) "
                    "VALUES (?, ?, ?, ?)",
                    (u_en, r["University_TC"], float(r["Latitude"]), float(r["Longitude"])),
                )
                uni_map[u_en] = cur.lastrowid

            l_en = r["Level_of_study_EN"]
            if l_en not in level_map:
                cur = conn.execute(
                    "INSERT INTO dim_study_level (name_en, name_tc) VALUES (?, ?)",
                    (l_en, r["Level_of_study_TC"]),
                )
                level_map[l_en] = cur.lastrowid

            s_en = r["Employment_Situation_EN"]
            if s_en not in status_map:
                cur = conn.execute(
                    "INSERT INTO dim_employment_status "
                    "(name_en, name_tc, is_full_time) VALUES (?, ?, ?)",
                    (
                        s_en,
                        r["Employment_Situation_TC"],
                        1 if s_en == "FT employment" else 0,
                    ),
                )
                status_map[s_en] = cur.lastrowid

            o_en = r["Occupation_EN"]
            if o_en not in occ_map:
                cur = conn.execute(
                    """INSERT INTO dim_occupation
                       (name_en, name_tc, is_non_ft, is_unspecified, is_unreported)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        o_en,
                        r["Occupation_TC"],
                        1 if o_en == "Not in Full-time Employment" else 0,
                        1 if o_en in UNSPECIFIED_OCCS else 0,
                        1 if o_en == "Workers not reporting any occupation" else 0,
                    ),
                )
                occ_map[o_en] = cur.lastrowid

        fact_rows = [
            (
                year_map[r["Academic_Year"]],
                uni_map[r["University_EN"]],
                level_map[r["Level_of_study_EN"]],
                status_map[r["Employment_Situation_EN"]],
                occ_map[r["Occupation_EN"]],
                int(r["Number_of_Graduates_Headcount"]),
            )
            for r in rows
        ]

        conn.executemany(
            """INSERT INTO fact_graduate_employment
            (year_id, university_id, level_id, status_id, occupation_id, headcount)
            VALUES (?, ?, ?, ?, ?, ?)""",
            fact_rows,
        )

    conn.execute("ANALYZE;")
    cnt, total = conn.execute(
        "SELECT COUNT(*), SUM(headcount) FROM fact_graduate_employment"
    ).fetchone()
    conn.close()
    return cnt, total


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="experiment-etl",
        description="Rebuild the employment SQLite database from the source CSV.",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help="Source CSV path (default: bundled raw dataset).",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Output SQLite path (default: bundled database used by the app).",
    )
    args = parser.parse_args(argv)

    cnt, total = build_db(args.csv, args.db)
    print(f"finish -> {args.db}：count {cnt} rows，total {total:,}")


if __name__ == "__main__":
    main()
