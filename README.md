## 项目结构

```text
analysis/
├── src/
│   └── analysis/
│       ├── __init__.py
│       ├── __main__.py
│       ├── main.py
│       ├── api.py                   # 路由与静态页面挂载
│       ├── elt.py                   # 建库
│       ├── resources/
│       │   ├── employment.db        # SQLite 数据库
│       │   └── raw/
│       │       └── Graduate_Employment_Situation_Chi_Eng_geotagging_converted.csv
│       └── static/
│           └── index.html           # 前端页面
├── pyproject.toml                   # 项目元数据、依赖、脚本与 uv 构建配置
├── uv.lock
├── .python-version
├── .gitignore
└── README.md
```

`dist/` 为本地 `uv build` 生成的打包产物，不提交到仓库。

## 快速开始

已安装 [uv](https://docs.astral.sh/uv/)。

```powershell
uv sync
uv run analysis
```

## 接口概览

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/v1/dimensions` | 学年、大学、学历、就业状态、职业维度 |
| POST | `/api/v1/records` | 明细查询（分页、排序） |
| POST | `/api/v1/stats/summary` | 总量统计 |
| POST | `/api/v1/stats/by-university` | 按大学统计 |
| POST | `/api/v1/stats/by-occupation` | 按职业统计 |
| POST | `/api/v1/stats/by-status` | 按就业状态统计 |
| POST | `/api/v1/stats/trend` | 逐年趋势与同比 |
| POST | `/api/v1/stats/by-year-status` | 学年 × 就业状态交叉表 |

数据覆盖 2009/10–2024/25 学年、8 所大学，共 6,457 条记录、335,405 人次。
