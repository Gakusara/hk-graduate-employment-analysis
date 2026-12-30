import json
import socket
import threading
import time
import urllib.request
from collections import defaultdict

import pytest
import uvicorn

from analysis.api import create_app

BASE_FILTERS = {
    "year_from": 2009,
    "year_to": 2024,
    "university_ids": [],
    "level_ids": [],
    "status_ids": [],
    "occupation_ids": [],
}


@pytest.fixture(scope="module")
def base_url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    config = uvicorn.Config(
        create_app(),
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)

    yield f"http://127.0.0.1:{port}"

    server.should_exit = True
    thread.join(timeout=5)


def get_page(base_url: str, path: str) -> str:
    with urllib.request.urlopen(base_url + path) as response:
        assert response.status == 200
        return response.read().decode("utf-8")


def post_json(base_url: str, path: str, payload: dict | None = None) -> dict:
    body = json.dumps(payload if payload is not None else BASE_FILTERS).encode()
    request = urllib.request.Request(
        base_url + path,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        assert response.status == 200
        return json.loads(response.read())


def test_page_is_english_and_has_share_trend_chart(base_url: str):
    page = get_page(base_url, "/")

    assert "echarts@5.5.1" in page
    assert "function EChart" in page
    assert "Employment Status Share by Academic Year" in page
    assert "Graduate Employment Dashboard" in page
    assert "<Title" not in page
    assert "/api/v1/stats/trend" not in page
    assert not any("\u4e00" <= ch <= "\u9fff" for ch in page)


def test_university_ranking_uses_filtered_total_for_share(base_url: str):
    data = post_json(base_url, "/api/v1/stats/by-university?limit=3")

    assert data["total"] == 335405
    assert [item["university"] for item in data["items"]] == [
        "The Hong Kong Polytechnic University",
        "The University of Hong Kong",
        "The Chinese University of Hong Kong",
    ]
    assert [item["share_pct"] for item in data["items"]] == [20.28, 18.3, 18.04]
    assert sum(item["share_pct"] for item in data["items"]) == pytest.approx(56.62)


def test_university_share_respects_filters(base_url: str):
    payload = {**BASE_FILTERS, "university_ids": [8]}
    data = post_json(base_url, "/api/v1/stats/by-university", payload)

    assert data["total"] == 61364
    assert len(data["items"]) == 1
    assert data["items"][0]["headcount"] == 61364
    assert data["items"][0]["share_pct"] == 100.0


def test_university_ranking_empty_result_has_no_share(base_url: str):
    payload = {**BASE_FILTERS, "university_ids": [999]}
    data = post_json(base_url, "/api/v1/stats/by-university", payload)

    assert data == {"items": [], "total": 0}


def test_occupation_ranking_has_share_and_ignores_occupation_filter(base_url: str):
    data = post_json(base_url, "/api/v1/stats/by-occupation?limit=3")

    assert data["total"] == 335405
    assert [item["share_pct"] for item in data["items"]] == [26.23, 16.61, 12.87]

    filtered = post_json(
        base_url,
        "/api/v1/stats/by-occupation?limit=3",
        {**BASE_FILTERS, "occupation_ids": [4]},
    )
    assert filtered == data


def test_status_ranking_keeps_existing_totals(base_url: str):
    data = post_json(base_url, "/api/v1/stats/by-status")

    assert data["total"] == 335405
    assert data["items"][0]["status"] == "FT employment"
    assert data["items"][0]["headcount"] == 247417
    assert data["items"][0]["share_pct"] == 73.77


def test_records_use_english_dimension_labels(base_url: str):
    data = post_json(base_url, "/api/v1/records")
    item = data["items"][0]

    assert data["total_rows"] == 6457
    for field in ("university", "level", "status", "occupation"):
        assert item[field]
        assert not any("\u4e00" <= ch <= "\u9fff" for ch in item[field])


def test_year_status_share_is_normalized_per_year(base_url: str):
    data = post_json(base_url, "/api/v1/stats/by-year-status")
    totals = defaultdict(int)

    assert {row["status"] for row in data["items"]} == {
        "FT employment",
        "Further studies",
        "Others",
        "Underemployed",
        "Unemployed",
    }
    for row in data["items"]:
        assert row["share_pct"] is not None
        totals[row["academic_year"]] += row["share_pct"]

    assert len(totals) == 16
    for year, total in totals.items():
        assert total == pytest.approx(100.0, abs=0.05), year


def test_trend_returns_all_years_and_zero_fills_missing_values(base_url: str):
    payload = {
        **BASE_FILTERS,
        "university_ids": [1],
        "level_ids": [1],
        "status_ids": [2],
    }
    items = post_json(base_url, "/api/v1/stats/trend", payload)["items"]

    assert len(items) == 16
    assert items[0]["academic_year"] == "2009/10"
    assert items[0]["headcount"] == 162
    assert items[0]["yoy_pct"] is None
    assert items[-1]["academic_year"] == "2024/25"
    assert items[-1]["headcount"] == 0
    assert items[-1]["yoy_pct"] == -100.0
    assert items[-2]["academic_year"] == "2023/24"
    assert items[-2]["headcount"] == 4


def test_default_trend_has_sixteen_years(base_url: str):
    items = post_json(base_url, "/api/v1/stats/trend")["items"]

    assert len(items) == 16
    assert items[0]["academic_year"] == "2009/10"
    assert items[-1]["academic_year"] == "2024/25"
    assert all("headcount" in item and "yoy_pct" in item for item in items)
