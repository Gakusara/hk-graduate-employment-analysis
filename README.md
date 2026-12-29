# 毕业生就业数据看板

一个可直接运行的毕业生就业数据分析项目：**FastAPI + SQLite** 提供接口，**React + Ant Design** 单页应用由后端托管。数据库、原始 CSV 和前端页面均随 Python 包一起分发，安装 wheel 后即可启动。

## 项目结构

```text
experiment/
├── docs/
│   └── TUTORIAL.md                  # 扩展教学文档
├── src/
│   └── experiment/
│       ├── __init__.py              # 包元数据
│       ├── __main__.py              # python -m experiment 入口
│       ├── main.py                  # CLI：启动 Web 服务
│       ├── api.py                   # FastAPI 路由器与静态页面挂载
│       ├── elt.py                   # CSV → SQLite 建库脚本
│       ├── resources/
│       │   ├── employment.db        # 随包 SQLite 数据库
│       │   └── raw/
│       │       └── Graduate_Employment_Situation_Chi_Eng_geotagging_converted.csv
│       └── static/
│           └── index.html           # 看板前端页面
├── pyproject.toml                   # 项目元数据、依赖、脚本与 uv 构建配置
├── uv.lock                          # 锁定依赖版本
├── .python-version                  # 本地 Python 版本（3.12）
├── .gitignore
├── README.md
└── dist/                            # uv build 生成的 wheel / sdist
```

## 快速开始

前置条件：已安装 [uv](https://docs.astral.sh/uv/)。

```powershell
uv sync
uv run experiment
```

然后打开 <http://127.0.0.1:8000>，接口文档位于 <http://127.0.0.1:8000/docs>。

也可以使用模块方式启动：

```powershell
uv run python -m experiment
```

### 启动参数

```text
uv run experiment [--host 127.0.0.1] [--port 8000] [--db DB_PATH] [--reload]
```

- `--db`：指定 SQLite 数据库；未指定时依次使用环境变量 `EXPERIMENT_DB_PATH`、包内 `resources/employment.db`。
- `--reload`：Python 文件变更时自动重启，适用于开发。

```powershell
uv run experiment --port 8080 --reload
uv run experiment --db .\data\custom.db
```

## 重建数据库

原始 CSV 已内置在包中，ETL 默认读取该 CSV 并覆盖包内数据库：

```powershell
uv run experiment-etl
```

也可以显式指定输入和输出：

```powershell
uv run experiment-etl --csv .\raw.csv --db .\data\employment.db
```

## 打包

```powershell
uv build
```

命令会在 `dist/` 下生成源码包（`.tar.gz`）和可安装的纯 Python wheel（`.whl`）。wheel 包含启动服务所需的代码、数据库、原始 CSV 和静态页面。

验证 wheel 可独立安装运行：

```powershell
uv venv .venv-wheel
uv pip install --python .venv-wheel\Scripts\python.exe .\dist\experiment-0.1.0-py3-none-any.whl
.venv-wheel\Scripts\experiment.exe
```

macOS / Linux 下对应虚拟环境路径为 `.venv-wheel/bin/python` 和 `.venv-wheel/bin/experiment`。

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

## 说明

- 前端通过 unpkg 加载 React、Ant Design 等 CDN 资源，首次打开页面需要网络连接。
- `docs/TUTORIAL.md` 是一份更完整的扩展教学文档，其中 `backend/`、`frontend/` 等目录属于教学示例布局，与本项目当前的精简结构不完全对应。
