# 一小时从零上手指南：SQLite 3 + FastAPI + 混合模糊搜索

这份文档面向零基础或刚接触后端开发的新手，以**“1 小时敲出完整可运行后端、彻底读懂每一行代码”**为目标。

文档包含两部分：
1. **项目目录全景**：拆解当前仓库里每个文件夹、每个文件的作用。
2. **阶段 1 → 阶段 5 精简教学版**：把核心机制浓缩为 4 个独立文件（约 380 行代码），使用独立的 `mini_employment.db`，**不会覆盖**项目里已经生成的 `data/graduate_employment.db`。

---

## 60 分钟时间分配表

| 阶段 | 建议耗时 | 核心目标 | 产出文件 |
| :--- | :--- | :--- | :--- |
| **阶段 1** | 0–10 min | 摸透真实 CSV 数据的分布与隐藏口径陷阱 | `stage1_explore.py` |
| **阶段 2** | 10–25 min | 星型模型建表、一键导入 SQLite、覆盖索引 | `stage2_etl.py` → `mini_employment.db` |
| **阶段 3** | 25–35 min | FastAPI 骨架、Pydantic 校验、参数化防注入、422 拦截 | `app_mini.py`（前半部分） |
| **阶段 4** | 35–50 min | 4 种进阶 SQL 下沉数据库（`CASE WHEN` / 窗口函数 / CTE / 补零 `LAG`） | `app_mini.py`（追加 4 个接口） |
| **阶段 5** | 50–60 min | 四级混合模糊搜索（别名 + FTS5 + 拼写容错 + TF-IDF） | `stage5_search.py` + 挂载搜索接口 |

---

## 前置导读：完整项目的文件与文件夹作用

把整个项目想象成一条流水线：**原始数据（`data/`） → 后端算账与搜索（`backend/`） → 前端展示（`frontend/`）**。

### 1. 数据层 `data/`
- `data/raw/Graduate_Employment_Situation_Chi_Eng_geotagging_converted.csv`：原始 6,457 行 CSV，原则是**只读不改**，随时可以重跑建库。
- `data/graduate_employment.db`：ETL 生成的 SQLite 3 单文件数据库（含表、覆盖索引、FTS5 索引）。
- `data/graduate_employment.db-wal` / `-shm`：SQLite WAL（预写日志）模式自动生成的读写并发辅助文件，**不要手动删除**。

### 2. Python 后端层 `backend/`
> 各子目录下空的 `__init__.py` 用于声明 Python 包（package），使模块间可以互相 `import`。

- `backend/main.py`：**后端总入口（前台接待）**。启动 FastAPI、配置跨域 CORS、统计接口耗时、注册 `/api/v1/...` 路由，不直接写 SQL。
- `backend/db/`（数据库基础设施）
  - `schema.sql`：数据库建表图纸（1 事实表 + 5 维度表 + 1 别名表 + 5 覆盖索引 + 2 FTS5 虚拟表）。
  - `connection.py`：只读连接管理、SQLite 性能 `PRAGMA` 调优、`EXPLAIN QUERY PLAN` 封装。
- `backend/etl/`（离线清洗与入库）
  - `text_norm.py`：繁简转换与香港异体字归一（如 `衞→卫`）、小写去标点、中英混合分词。
  - `aliases.py`：48 个标准实体的领域元数据与 544 条中英简称/港陆同义词典（如 `核數師↔审计`、`码农↔程序员`）。
  - `build_db.py`：幂等建库脚本，含数据完整性断言校验与 `ANALYZE`。
- `backend/schemas/`（入参安检）
  - `models.py`：Pydantic v2 请求模型，自动拦截非法参数并生成 `/docs` 接口文档。
- `backend/services/`（核心业务引擎）
  - `search_service.py`：四级混合模糊检索与时间/中文复合词解析。
  - `query_service.py`：白名单动态 SQL 构建器、冲突拦截、级联 Facet、趋势/LQ/去向/审计/分页查询及数据质量警告生成。

### 3. React + Ant Design 前端层 `frontend/`
- `package.json` / `package-lock.json`：前端依赖清单与版本锁（`react`、`antd`、`echarts`、`vite`）。
- `vite.config.js`：开发服务器配置，将 `/api` 请求自动代理到 `127.0.0.1:8000`。
- `index.html`：单页应用唯一 HTML 壳子（含 `<div id="root">`）。
- `src/main.jsx`：React 启动入口，注入 Ant Design 中文语言包。
- `src/api.js`：统一封装后端 `fetch` 调用与报错解析。
- `src/App.jsx`：全局 `filters` 状态管理、级联 Facet 刷新与整体页面骨架。
- `src/components/`：
  - `EChart.jsx`：ECharts 响应式 React 封装组件。
  - `QueryPlanCard.jsx`：展示 SQLite `EXPLAIN QUERY PLAN` 与耗时的小卡片。
  - `SearchAndFilterBar.jsx`：顶部智能搜索、解析置信度标签、级联筛选、口径切换与质量警告条。
  - `TrendsTab.jsx` / `UniversityLqTab.jsx` / `DestinationsTab.jsx` / `AuditTab.jsx` / `RecordsTab.jsx`：5 个业务分析标签页。

> `frontend/node_modules/`、`frontend/dist/`、`backend/**/__pycache__/` 均为工具自动生成目录，无需手写，也不应提交到 Git。

---

## 阶段 1（0–10 min）：用 30 行代码把真实数据摸透

### 为什么要先做这一步？
新手最大的坑是**没看清数据里的逻辑关系就动手建表写接口**。跑完下面 30 行脚本，你会立刻发现 3 个决定后续架构的真实规律：
1. 全表 6,457 行、335,405 总人次，无空值。
2. **强结构耦合**：4 种非全职状态（升学、失业、就业不足、其他）100% 绑定唯一占位职业 `Not in Full-time Employment`，和具体职业互斥。
3. **隐形分母陷阱**：全职就业中「未有提供资料（未报职业）」占比从 2009/10 的 **2.5%** 飙升至 2024/25 的 **17.0%**。

### 代码本体：`stage1_explore.py`

```python
import csv
from collections import Counter, defaultdict

CSV_PATH = "data/raw/Graduate_Employment_Situation_Chi_Eng_geotagging_converted.csv"

with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

print(f"总行数: {len(rows)}, 总人次: {sum(int(r['Number_of_Graduates_Headcount']) for r in rows):,}")

# 1. 看各维度有多少不重复的值
for col in ["Academic_Year", "University_EN", "Level_of_study_EN", "Employment_Situation_EN", "Occupation_EN"]:
    print(f"  {col}: {len({r[col] for r in rows})} 种取值")

# 2. 验证「就业状态 × 职业」强耦合：非全职是否只对应唯一占位值？
status_to_occs = defaultdict(set)
for r in rows:
    status_to_occs[r["Employment_Situation_EN"]].add(r["Occupation_EN"])
print("\n各状态对应的职业数量:")
for s, occs in status_to_occs.items():
    print(f"  {s}: {len(occs)} 种 -> 示例 {list(occs)[:2]}")

# 3. 发现口径陷阱：历年全职就业里「未报职业」的占比漂移
yr_ft, yr_unrep = Counter(), Counter()
for r in rows:
    if r["Employment_Situation_EN"] == "FT employment":
        hc = int(r["Number_of_Graduates_Headcount"])
        yr_ft[r["Academic_Year"]] += hc
        if r["Occupation_EN"] == "Workers not reporting any occupation":
            yr_unrep[r["Academic_Year"]] += hc

print("\n全职「未报职业」占比变化（首尾年份）:")
for y in ["2009/10", "2018/19", "2022/23", "2024/25"]:
    print(f"  {y}: {yr_unrep[y]}/{yr_ft[y]} = {yr_unrep[y] / yr_ft[y] * 100:.1f}%")
```

### 1 分钟验收
在项目根目录运行：

```powershell
python stage1_explore.py
```

确认输出 `总行数: 6457, 总人次: 335,405`，非全职 4 种状态都只对应 1 种职业，未报率 `2.5% → 17.0%`。

---

## 阶段 2（10–25 min）：星型建模 + 一键导入 SQLite + 覆盖索引

### 核心原理
1. **星型模型（Star Schema）**：把重复出现 6,457 遍的学校名、坐标、职业名抽成 **5 张小维度表**，主表 `fact_graduate_employment` 只存 **5 个整数外键 + `headcount`**。整数比对远快于长字符串，且消除了 38,742 个重复地理坐标单元格。
2. **覆盖索引（Covering Index）**：普通索引找到行号后还要回主表取 `headcount`。把 `headcount` 放在复合索引最后一列，SQLite 只读索引就能直接算出 `SUM(headcount)`，无需回表。
3. **`ANALYZE;`**：导入完必须执行，让 SQLite 收集索引分布统计信息（`sqlite_stat1`），查询优化器才会稳定选择覆盖索引。

### 代码本体：`stage2_etl.py`

```python
import csv
import sqlite3

CSV_PATH = "data/raw/Graduate_Employment_Situation_Chi_Eng_geotagging_converted.csv"
DB_PATH = "mini_employment.db"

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
    year_id       INTEGER PRIMARY KEY,   -- 2009 代表 2009/10，整数方便 BETWEEN 范围查询
    academic_year TEXT NOT NULL UNIQUE
);
CREATE TABLE dim_university (
    university_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name_en       TEXT NOT NULL UNIQUE,
    name_tc       TEXT NOT NULL UNIQUE,
    latitude      REAL NOT NULL,         -- 坐标只存 8 行，消除 6457 行冗余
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
    is_full_time  INTEGER NOT NULL       -- 1=全职，0=非全职
);
CREATE TABLE dim_occupation (
    occupation_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    name_en        TEXT NOT NULL UNIQUE,
    name_tc        TEXT NOT NULL UNIQUE,
    is_non_ft      INTEGER NOT NULL,     -- 1=Not in Full-time Employment 占位项
    is_unspecified INTEGER NOT NULL,     -- 1=未报/无法分类/未列明（算 known_ft 时排除）
    is_unreported  INTEGER NOT NULL      -- 1=未有提供资料（审计专用）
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

-- 核心覆盖复合索引：尾部附带 headcount，避免回表
CREATE INDEX idx_status_year_occ_cov
    ON fact_graduate_employment (status_id, year_id, occupation_id, university_id, level_id, headcount);
CREATE INDEX idx_occ_year_cov
    ON fact_graduate_employment (occupation_id, year_id, university_id, level_id, status_id, headcount);
"""


def build_db():
    with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA_SQL)

    year_map, uni_map, level_map, status_map, occ_map = {}, {}, {}, {}, {}

    with conn:  # 单事务批量写入
        for r in rows:
            y = r["Academic_Year"]
            if y not in year_map:
                yid = int(y.split("/")[0])
                conn.execute("INSERT INTO dim_academic_year VALUES (?, ?)", (yid, y))
                year_map[y] = yid

            u_en = r["University_EN"]
            if u_en not in uni_map:
                cur = conn.execute(
                    "INSERT INTO dim_university (name_en, name_tc, latitude, longitude) VALUES (?, ?, ?, ?)",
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
                    "INSERT INTO dim_employment_status (name_en, name_tc, is_full_time) VALUES (?, ?, ?)",
                    (s_en, r["Employment_Situation_TC"], 1 if s_en == "FT employment" else 0),
                )
                status_map[s_en] = cur.lastrowid

            o_en = r["Occupation_EN"]
            if o_en not in occ_map:
                cur = conn.execute(
                    """INSERT INTO dim_occupation (name_en, name_tc, is_non_ft, is_unspecified, is_unreported)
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
    cnt, total = conn.execute("SELECT COUNT(*), SUM(headcount) FROM fact_graduate_employment").fetchone()
    print(f"建库完成 -> {DB_PATH}：事实表 {cnt} 行，总人次 {total:,}")
    conn.close()


if __name__ == "__main__":
    build_db()
```

### 1 分钟验收
```powershell
python stage2_etl.py
```
确认打印 `事实表 6457 行，总人次 335,405`。

> **完整项目对照**：`backend/db/schema.sql`、`backend/etl/build_db.py`。

---

## 阶段 3（25–35 min）：最小 FastAPI 骨架 + 防注入动态筛选 + 422 冲突拦截

### 核心原理
1. **`conn.row_factory = sqlite3.Row`**：让 SQLite 返回按列名访问的记录对象，可直接 `dict(r)` 序列化为 JSON。
2. **Pydantic 参数安检**：把入参类型、范围、起止学年顺序约束在模型层，非法请求自动拦下。
3. **绝对防 SQL 注入**：
   - 用户传入的所有值只用 `?` 占位符传给驱动绑定，绝不做字符串插值；
   - 排序字段只能查白名单字典 `SORT_WHITELIST`；
   - 遇到“非全职状态 + 具体职业”的逻辑冲突，直接返回 HTTP 422 并给出可读中文提示。

### 代码本体：`app_mini.py`（前半部分）

```python
import sqlite3
from contextlib import contextmanager
from typing import Literal
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

DB_PATH = "mini_employment.db"
app = FastAPI(title="1小时教学版 · 香港毕业生就业分析 API")


@contextmanager
def get_conn():
    # 只读模式打开 + 内存临时表，兼顾安全与查询性能
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA temp_store = MEMORY;")
    try:
        yield conn
    finally:
        conn.close()


# --- 入参校验模型 ---
class FilterReq(BaseModel):
    year_from: int = Field(2009, ge=2009, le=2024)
    year_to: int = Field(2024, ge=2009, le=2024)
    university_ids: list[int] = Field(default_factory=list)
    level_ids: list[int] = Field(default_factory=list)
    status_ids: list[int] = Field(default_factory=list)
    occupation_ids: list[int] = Field(default_factory=list)
    include_plan: bool = False  # 开关：是否返回 SQLite EXPLAIN QUERY PLAN

    @model_validator(mode="after")
    def check_years(self):
        if self.year_from > self.year_to:
            raise ValueError("year_from 不能大于 year_to")
        return self


class RecordsReq(FilterReq):
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)
    sort_by: Literal["year", "headcount"] = "headcount"
    sort_dir: Literal["asc", "desc"] = "desc"


# --- 核心工具：参数化 WHERE 构造器 + 冲突拦截 ---
def build_where(req: FilterReq, use_status=True, use_occ=True) -> tuple[str, list]:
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


def check_conflict(conn: sqlite3.Connection, req: FilterReq):
    if not req.status_ids or not req.occupation_ids:
        return
    ft_id = conn.execute("SELECT status_id FROM dim_employment_status WHERE is_full_time=1").fetchone()[0]
    non_ft_occ = conn.execute("SELECT occupation_id FROM dim_occupation WHERE is_non_ft=1").fetchone()[0]
    if ft_id not in req.status_ids and any(o != non_ft_occ for o in req.occupation_ids):
        raise HTTPException(422, "筛选冲突：非全职状态在数据中无具体职业分类，请取消职业筛选或勾选全职就业。")


def get_plan(conn, sql, params):
    return [r["detail"] for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()]


# 接口 1：维度字典（给前端下拉框用）
@app.get("/api/v1/dimensions")
def api_dimensions():
    with get_conn() as conn:
        return {
            "years": [dict(r) for r in conn.execute("SELECT * FROM dim_academic_year ORDER BY year_id")],
            "universities": [dict(r) for r in conn.execute("SELECT * FROM dim_university ORDER BY university_id")],
            "levels": [dict(r) for r in conn.execute("SELECT * FROM dim_study_level ORDER BY level_id")],
            "statuses": [dict(r) for r in conn.execute("SELECT * FROM dim_employment_status ORDER BY status_id")],
            "occupations": [dict(r) for r in conn.execute("SELECT * FROM dim_occupation ORDER BY occupation_id")],
        }


# 接口 2：服务端分页 + 白名单排序明细
SORT_WHITELIST = {"year": "f.year_id", "headcount": "f.headcount"}


@app.post("/api/v1/records")
def api_records(req: RecordsReq):
    with get_conn() as conn:
        check_conflict(conn, req)
        where_sql, params = build_where(req)
        order_col = SORT_WHITELIST[req.sort_by]
        order_dir = "ASC" if req.sort_dir == "asc" else "DESC"
        sql = f"""
            SELECT y.academic_year, u.name_tc AS university, l.name_tc AS level,
                   s.name_tc AS status, o.name_tc AS occupation, f.headcount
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
        total = conn.execute(f"SELECT COUNT(*) FROM fact_graduate_employment f WHERE {where_sql}", params).fetchone()[0]
        return {"total_rows": total, "items": items, "plan": get_plan(conn, sql, full_params) if req.include_plan else None}
```

### 1 分钟验收
```powershell
python -m uvicorn app_mini:app --reload --port 8001
```
浏览器打开 `http://127.0.0.1:8001/docs`：
- 调 `GET /api/v1/dimensions`：看到完整维度字典；
- 调 `POST /api/v1/records`，故意传 `{"status_ids": [2], "occupation_ids": [1]}` → 收到 `422` 冲突拦截。

> **完整项目对照**：`backend/main.py`、`backend/schemas/models.py`、`backend/db/connection.py`。

---

## 阶段 4（35–50 min）：把 4 大核心分析下沉到 SQLite

按 SQL 复杂度从低到高掌握 4 个核心招式，直接**追加到 `app_mini.py` 末尾**：

1. **招式 1 — 条件聚合 `SUM(CASE WHEN ...)`（`audit`）**：1 趟扫描同时算出总人次、全职、未报职业率。
2. **招式 2 — 窗口占比 `SUM(...) OVER (PARTITION BY ...)`（`destinations`）**：在每行直接拿到当年总人数当分母，不用二次 `JOIN`。
3. **招式 3 — `WITH` CTE 搭积木（`lq`）**：把区位商 `LQ = (本校该职业占比) ÷ (全港该职业占比)` 拆成 4 块清晰的临时表再合并，彻底告别多层嵌套。
4. **招式 4 — `CROSS JOIN` 时间轴补零 + `LAG()` 窗口算同比（`trends`）**：原表不存人数为 0 的行，若直接用 `LAG()` 会跳年误算同比；因此先用 `top_occ CROSS JOIN year_spine` 生成完整网格、`LEFT JOIN` 补 0，再算 `LAG()` 与双口径占比（`raw_ft_pct` vs `known_ft_pct`）。

### 代码本体：追加到 `app_mini.py` 末尾

```python
# === 阶段 4：4 大 SQLite 分析接口（按 SQL 难度由浅入深） ===

# 招式 1：条件聚合 CASE WHEN —— 各高校「未报职业率」口径审计
@app.post("/api/v1/analytics/audit")
def api_audit(req: FilterReq):
    with get_conn() as conn:
        where_sql, params = build_where(req, use_status=False, use_occ=False)
        sql = f"""
            SELECT u.name_tc AS university,
                   SUM(f.headcount) AS total_all,
                   SUM(CASE WHEN s.is_full_time = 1 THEN f.headcount ELSE 0 END) AS ft_total,
                   SUM(CASE WHEN s.is_full_time = 1 AND o.is_unreported = 1 THEN f.headcount ELSE 0 END) AS unreported,
                   ROUND(100.0 * SUM(CASE WHEN s.is_full_time = 1 AND o.is_unreported = 1 THEN f.headcount ELSE 0 END)
                         / NULLIF(SUM(CASE WHEN s.is_full_time = 1 THEN f.headcount ELSE 0 END), 0), 2) AS unreported_pct
            FROM fact_graduate_employment f
            JOIN dim_university u ON u.university_id = f.university_id
            JOIN dim_employment_status s ON s.status_id = f.status_id
            JOIN dim_occupation o ON o.occupation_id = f.occupation_id
            WHERE {where_sql}
            GROUP BY u.university_id
            ORDER BY unreported_pct DESC
        """
        rows = [dict(r) for r in conn.execute(sql, params)]
        return {"items": rows, "plan": get_plan(conn, sql, params) if req.include_plan else None}


# 招式 2：窗口函数算当年分母 —— 16年去向迁移（看见 FT 降10% 与 Others 翻三倍）
@app.post("/api/v1/analytics/destinations")
def api_destinations(req: FilterReq):
    with get_conn() as conn:
        where_sql, params = build_where(req, use_status=False, use_occ=False)
        sql = f"""
            WITH yearly AS (
                SELECT y.year_id, y.academic_year, s.name_en AS status, SUM(f.headcount) AS hc
                FROM fact_graduate_employment f
                JOIN dim_academic_year y ON y.year_id = f.year_id
                JOIN dim_employment_status s ON s.status_id = f.status_id
                WHERE {where_sql}
                GROUP BY y.year_id, s.status_id
            )
            SELECT academic_year, status, hc,
                   ROUND(100.0 * hc / SUM(hc) OVER (PARTITION BY year_id), 2) AS share_pct
            FROM yearly
            ORDER BY year_id, status
        """
        return {"items": [dict(r) for r in conn.execute(sql, params)]}


# 招式 3：WITH CTE 搭积木 —— 香港八大「就业护城河」区位商 (LQ)
@app.post("/api/v1/analytics/lq")
def api_lq(req: FilterReq, min_headcount: int = 150):
    with get_conn() as conn:
        where_sql, params = build_where(req, use_status=False, use_occ=False)
        sql = f"""
            WITH uni_occ AS (
                -- 默认用「已知职业全职」口径，避免 HKU/HKBU 高未报率压低占比
                SELECT f.university_id, f.occupation_id, SUM(f.headcount) AS hc
                FROM fact_graduate_employment f
                JOIN dim_employment_status s ON s.status_id = f.status_id
                JOIN dim_occupation o ON o.occupation_id = f.occupation_id
                WHERE s.is_full_time = 1 AND o.is_unspecified = 0 AND {where_sql}
                GROUP BY f.university_id, f.occupation_id
            ),
            uni_tot AS (SELECT university_id, SUM(hc) AS u_tot FROM uni_occ GROUP BY university_id),
            hk_occ  AS (SELECT occupation_id, SUM(hc) AS o_tot FROM uni_occ GROUP BY occupation_id),
            hk_tot  AS (SELECT SUM(hc) AS all_tot FROM uni_occ)
            SELECT u.name_tc AS university, o.name_tc AS occupation, uo.hc AS headcount,
                   ROUND(100.0 * uo.hc / ut.u_tot, 2) AS uni_pct,
                   ROUND(100.0 * ho.o_tot / ht.all_tot, 2) AS hk_pct,
                   ROUND((1.0 * uo.hc / ut.u_tot) / (1.0 * ho.o_tot / ht.all_tot), 2) AS lq
            FROM uni_occ uo
            JOIN uni_tot ut ON ut.university_id = uo.university_id
            JOIN hk_occ ho  ON ho.occupation_id = uo.occupation_id
            CROSS JOIN hk_tot ht
            JOIN dim_university u ON u.university_id = uo.university_id
            JOIN dim_occupation o ON o.occupation_id = uo.occupation_id
            WHERE uo.hc >= ?
            ORDER BY lq DESC
            LIMIT 20
        """
        full_params = [*params, min_headcount]
        rows = [dict(r) for r in conn.execute(sql, full_params)]
        return {"items": rows, "plan": get_plan(conn, sql, full_params) if req.include_plan else None}


# 招式 4：CROSS JOIN 时间轴补零 + LAG() 同比 + 双口径对比（趋势分析）
@app.post("/api/v1/analytics/trends")
def api_trends(req: FilterReq):
    with get_conn() as conn:
        check_conflict(conn, req)
        where_num, p_num = build_where(req, use_status=False, use_occ=True)
        where_coh, p_coh = build_where(req, use_status=False, use_occ=False)
        sql = f"""
            WITH year_spine AS (
                SELECT year_id, academic_year FROM dim_academic_year WHERE year_id BETWEEN ? AND ?
            ),
            agg AS (
                SELECT f.occupation_id, f.year_id, SUM(f.headcount) AS hc
                FROM fact_graduate_employment f
                JOIN dim_employment_status s ON s.status_id = f.status_id
                JOIN dim_occupation o ON o.occupation_id = f.occupation_id
                WHERE s.is_full_time = 1 AND o.is_unspecified = 0 AND {where_num}
                GROUP BY f.occupation_id, f.year_id
            ),
            top_occ AS (
                SELECT occupation_id FROM agg GROUP BY occupation_id ORDER BY SUM(hc) DESC LIMIT 5
            ),
            denoms AS (
                SELECT f.year_id,
                       SUM(CASE WHEN s.is_full_time = 1 THEN f.headcount ELSE 0 END) AS d_ft,
                       SUM(CASE WHEN s.is_full_time = 1 AND o.is_unspecified = 0 THEN f.headcount ELSE 0 END) AS d_known
                FROM fact_graduate_employment f
                JOIN dim_employment_status s ON s.status_id = f.status_id
                JOIN dim_occupation o ON o.occupation_id = f.occupation_id
                WHERE {where_coh}
                GROUP BY f.year_id
            ),
            grid AS (
                -- 笛卡尔积补齐缺年（隐式0变成显式0），防止 LAG() 跨年误算同比
                SELECT t.occupation_id, o.name_tc AS occupation, y.year_id, y.academic_year,
                       COALESCE(a.hc, 0) AS headcount
                FROM top_occ t
                JOIN dim_occupation o ON o.occupation_id = t.occupation_id
                CROSS JOIN year_spine y
                LEFT JOIN agg a ON a.occupation_id = t.occupation_id AND a.year_id = y.year_id
            ),
            with_lag AS (
                SELECT g.*,
                       LAG(g.headcount) OVER (PARTITION BY g.occupation_id ORDER BY g.year_id) AS prev_hc,
                       d.d_ft, d.d_known
                FROM grid g
                LEFT JOIN denoms d ON d.year_id = g.year_id
            )
            SELECT occupation, academic_year, headcount, prev_hc,
                   CASE WHEN prev_hc > 0 THEN ROUND(100.0 * (headcount - prev_hc) / prev_hc, 2) END AS yoy_pct,
                   ROUND(100.0 * headcount / NULLIF(d_ft, 0), 2) AS raw_ft_pct,
                   ROUND(100.0 * headcount / NULLIF(d_known, 0), 2) AS known_ft_pct
            FROM with_lag
            ORDER BY occupation_id, year_id
        """
        full_params = [req.year_from, req.year_to, *p_num, *p_coh]
        rows = [dict(r) for r in conn.execute(sql, full_params)]
        return {"items": rows, "plan": get_plan(conn, sql, full_params) if req.include_plan else None}
```

### 1 分钟验收
在 `/docs` 里测试 `/api/v1/analytics/lq` 和 `/api/v1/analytics/trends`（将 `include_plan` 设为 `true`）：
- `lq` 返回教大教学 `4.59`、浸大记者 `3.4`、港大法律 `3.32`、科大工程 `2.23`；
- `plan` 中出现 **`USING COVERING INDEX idx_status_year_occ_cov`** 或 **`idx_occ_year_cov`**。

> **完整项目对照**：`backend/services/query_service.py`。

---

## 阶段 5（50–60 min）：四级混合模糊搜索（SQLite FTS5 + 拼写容错 + TF-IDF）

### 流水线执行顺序

```text
用户输入（如 "polyu 程序员 2020-2024" / "hksut programer" / "電腦程序員"）
   │
   ▼ 第 0 级：繁简/异体字归一 + 正则提取时间范围（2020-2024、近年）
   ▼ 第 1 级：SQLite B-tree 精确别名（毫秒级解决 polyu / 港大 / 审计 / 码农）
   ▼ 第 2 级：SQLite 原生 FTS5（unicode61 BM25 英文前缀 + trigram 中英子串）
   ▼ 第 3 级：Levenshtein 编辑距离 + 缩略子序列（解决 programer / hksut / accnt）
   ▼ 第 4 级：scikit-learn TF-IDF 字符向量余弦兜底（解决未录词典长短语）
   │
   ▼ 输出结构化筛选条件 resolved_filters，直接透传给阶段 4 的分析接口
```

### 代码本体：`stage5_search.py`

```python
import re
import sqlite3
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

DB_PATH = "mini_employment.db"

# 1. 精简版繁简转换（覆盖高频繁体字与香港异体字「衞」）
TC_MAP = str.maketrans(
    "學專嶺師數書會業機測濟產療築統經聞職腦藝術衞衛計記課護資醫銷關險電類飛軟開網審",
    "学专岭师数书会业机测济产疗筑统经闻职脑艺术卫卫计记课护资医销关险电类飞软开网审",
)


def norm(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", " ", text.translate(TC_MAP).lower()).strip()


# 2. 精选港陆同义词与简称（展示模式，可随时扩展）
EXTRA_ALIASES = {
    ("university", "The Hong Kong Polytechnic University"): ["polyu", "理大", "港理工"],
    ("university", "The University of Hong Kong"): ["hku", "港大"],
    ("university", "The Hong Kong University of Science and Technology"): ["hkust", "ust", "科大", "港科大"],
    ("university", "The Chinese University of Hong Kong"): ["cuhk", "中大", "港中大"],
    ("occupation", "System Analysts and Computer Programmers"): [
        "it", "cs", "programmer", "software engineer", "程序员", "码农", "开发", "软件",
    ],
    ("occupation", "Accountants and Auditors"): ["accountant", "accounting", "audit", "cpa", "会计", "审计", "四大"],
    ("occupation", "Medical and Health Workers"): ["doctor", "nurse", "medical", "医生", "护士", "医疗", "卫生"],
    ("occupation", "Engineers"): ["engineer", "engineering", "工程师", "工科"],
    ("occupation", "Teaching Profession"): ["teacher", "教育", "教师", "老师"],
}


def build_search_tables():
    """给 mini_employment.db 补充别名表与 2 张 SQLite FTS5 虚拟表"""
    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
        DROP TABLE IF EXISTS fts_alias_trigram;
        DROP TABLE IF EXISTS fts_alias_bm25;
        DROP TABLE IF EXISTS dim_search_alias;

        CREATE TABLE dim_search_alias (
            alias_id     INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type  TEXT NOT NULL,
            entity_id    INTEGER NOT NULL,
            canonical_en TEXT NOT NULL,
            canonical_tc TEXT NOT NULL,
            alias_norm   TEXT NOT NULL
        );
        CREATE INDEX idx_alias_norm ON dim_search_alias (alias_norm);

        CREATE VIRTUAL TABLE fts_alias_bm25 USING fts5(
            alias_norm, canonical_en,
            content='dim_search_alias', content_rowid='alias_id', tokenize='unicode61'
        );
        CREATE VIRTUAL TABLE fts_alias_trigram USING fts5(
            alias_norm,
            content='dim_search_alias', content_rowid='alias_id', tokenize='trigram'
        );
    """)

    rows = []
    with conn:
        for etype, table, id_col in [
            ("university", "dim_university", "university_id"),
            ("occupation", "dim_occupation", "occupation_id"),
        ]:
            for eid, en, tc in conn.execute(f"SELECT {id_col}, name_en, name_tc FROM {table}"):
                cands = [en, tc, *EXTRA_ALIASES.get((etype, en), [])]
                for alias in {norm(c) for c in cands if norm(c)}:
                    rows.append((etype, eid, en, tc, alias))
        conn.executemany(
            "INSERT INTO dim_search_alias (entity_type, entity_id, canonical_en, canonical_tc, alias_norm) VALUES (?,?,?,?,?)",
            rows,
        )
        conn.execute("INSERT INTO fts_alias_bm25(fts_alias_bm25) VALUES('rebuild');")
        conn.execute("INSERT INTO fts_alias_trigram(fts_alias_trigram) VALUES('rebuild');")
    conn.close()
    print(f"FTS5 检索索引构建完成，共写入 {len(rows)} 条别名")


def edit_distance(a: str, b: str) -> int:
    """动态规划 Levenshtein 编辑距离"""
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, dp[0] = dp[0], i
        for j, cb in enumerate(b, 1):
            prev, dp[j] = dp[j], min(dp[j] + 1, dp[j - 1] + 1, prev + (ca != cb))
    return dp[-1]


def is_subseq(short: str, long: str) -> bool:
    it = iter(long)
    return all(ch in it for ch in short)


class MiniSearchEngine:
    def __init__(self):
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        self.aliases = [dict(r) for r in conn.execute("SELECT * FROM dim_search_alias")]
        conn.close()

        # 启动时预构建 TF-IDF 字符向量矩阵
        docs = {}
        for r in self.aliases:
            key = (r["entity_type"], r["entity_id"], r["canonical_en"], r["canonical_tc"])
            docs.setdefault(key, []).append(r["alias_norm"])
        self.keys = list(docs.keys())
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
        self.mat = self.vec.fit_transform([" ".join(docs[k]) for k in self.keys])

    def search(self, query: str) -> dict:
        # 第 0 级：提取时间范围
        filters = {}
        m = re.search(r"(20(?:09|1\d|2[0-4]))\s*[-~至]\s*(20(?:09|1\d|2[0-4]))", query)
        if m:
            filters["year_from"], filters["year_to"] = int(m.group(1)), int(m.group(2))
            query = query[: m.start()] + " " + query[m.end() :]
        elif "近年" in query:
            filters["year_from"], filters["year_to"] = 2020, 2024
            query = query.replace("近年", " ")

        tokens = [t for t in norm(query).split() if len(t) >= 2]
        hits = []
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            for tok in tokens:
                # 第 1 级：SQLite 索引精确匹配
                r = conn.execute("SELECT * FROM dim_search_alias WHERE alias_norm = ? LIMIT 1", (tok,)).fetchone()
                if r:
                    hits.append({"token": tok, "stage": "1_sqlite_exact", "score": 1.0, **dict(r)})
                    continue

                # 第 2 级：SQLite FTS5（BM25 英文前缀 / Trigram 中英子串）
                if len(tok) >= 3:
                    r = conn.execute(
                        """SELECT a.*, bm25(fts_alias_bm25) AS rk FROM fts_alias_bm25 f
                           JOIN dim_search_alias a ON a.alias_id = f.rowid
                           WHERE fts_alias_bm25 MATCH ? ORDER BY rk LIMIT 1""",
                        (f'"{tok}"*',),
                    ).fetchone()
                    if not r:
                        r = conn.execute(
                            """SELECT a.* FROM fts_alias_trigram t
                               JOIN dim_search_alias a ON a.alias_id = t.rowid
                               WHERE fts_alias_trigram MATCH ? LIMIT 1""",
                            (f'"{tok}"',),
                        ).fetchone()
                    if r:
                        hits.append({"token": tok, "stage": "2_sqlite_fts5", "score": 0.9, **dict(r)})
                        continue

                # 第 3 级：拼写容错（编辑距离 + 缩略子序列，解决 programer / hksut / accnt）
                best_typo = None
                for a in self.aliases:
                    tgt = a["alias_norm"]
                    sim = 1.0 - edit_distance(tok, tgt) / max(len(tok), len(tgt))
                    if len(tok) >= 4 and tok[0] == tgt[0] and is_subseq(tok, tgt):
                        sim = max(sim, 0.78)
                    if sim >= 0.72 and (not best_typo or sim > best_typo["score"]):
                        best_typo = {"token": tok, "stage": "3_typo_edit", "score": round(sim, 2), **a}
                if best_typo:
                    hits.append(best_typo)
                    continue

                # 第 4 级：TF-IDF 字符向量余弦相似度兜底
                sims = cosine_similarity(self.vec.transform([tok]), self.mat)[0]
                idx = int(sims.argmax())
                if sims[idx] >= 0.25:
                    et, eid, en, tc = self.keys[idx]
                    hits.append(
                        {
                            "token": tok,
                            "stage": "4_tfidf_cosine",
                            "score": round(float(sims[idx]), 2),
                            "entity_type": et,
                            "entity_id": eid,
                            "canonical_en": en,
                            "canonical_tc": tc,
                        }
                    )
        finally:
            conn.close()

        for h in hits:
            k = "university_ids" if h["entity_type"] == "university" else "occupation_ids"
            filters.setdefault(k, [])
            if h["entity_id"] not in filters[k]:
                filters[k].append(h["entity_id"])
        return {"resolved_filters": filters, "hits": hits}


if __name__ == "__main__":
    build_search_tables()
    eng = MiniSearchEngine()
    for q in ["polyu 程序员 2020-2024", "港大 审计", "電腦程序員", "hksut programer", "accnt", "software developer"]:
        res = eng.search(q)
        brief = [(h["canonical_tc"], h["stage"], h["score"]) for h in res["hits"]]
        print(f"搜 {q!r:26} -> 条件={res['resolved_filters']} | 命中={brief}")
```

### 挂载到 `app_mini.py` 末尾

```python
from stage5_search import MiniSearchEngine
_search_engine = MiniSearchEngine()


@app.get("/api/v1/search")
def api_search(q: str):
    return _search_engine.search(q)
```

### 1 分钟验收
```powershell
python stage5_search.py
```
确认 6 条测试词分别在不同层级命中，再回到 `http://127.0.0.1:8001/docs` 调 `GET /api/v1/search`。

> **完整项目对照**：`backend/etl/text_norm.py`、`backend/etl/aliases.py`、`backend/services/search_service.py`。

---

## 写完必做的 3 个小实验（检验真懂假懂）

1. **体验覆盖索引的威力**：把 `stage2_etl.py` 里两条 `CREATE INDEX` 注释掉重跑，再调用 `/api/v1/analytics/trends`（`include_plan: true`），对比 `SCAN fact_graduate_employment`（全表扫描）与 `SEARCH ... USING COVERING INDEX`（覆盖索引）。
2. **体验时间轴补零的必要性**：把 `trends` 里的 `CROSS JOIN year_spine` 删掉，挑一个部分年份为 0 的冷门职业，观察 `LAG()` 如何把不相邻的两年错算成同比。
3. **体验别名扩展**：在 `stage5_search.py` 的 `EXTRA_ALIASES` 里新增一条俗称（如 `"搬砖"`），重跑 `python stage5_search.py`，验证它在第 1 级毫秒级命中。

---

## 新手排错三段法

遇到接口报错或结果不对时，按从外到内的顺序二分定位：
1. **看请求**：打开浏览器 F12 → Network，确认发出去的 JSON 参数对不对。
2. **重放接口**：把同一个 JSON 贴进 `http://127.0.0.1:8001/docs` 重放，看终端 Python 报错行。
3. **单独跑 SQL**：把报错或算错的那条 SQL 贴进 SQLite 客户端单跑，并加上 `EXPLAIN QUERY PLAN` 检查逻辑与索引。
