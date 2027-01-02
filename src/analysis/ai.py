from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from typing import Annotated, Any

import httpx
from dotenv import find_dotenv, load_dotenv
from fastapi import APIRouter, HTTPException, Request
from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field, model_validator

load_dotenv(find_dotenv(usecwd=True) or None)

logger = logging.getLogger(__name__)

LLM_MODEL_ENV = "ANALYSIS_LLM_MODEL"
LLM_BASE_URL_ENV = "ANALYSIS_LLM_BASE_URL"
LLM_API_KEY_ENV = "ANALYSIS_LLM_API_KEY"
API_BASE_URL_ENV = "ANALYSIS_API_BASE_URL"

SYSTEM_PROMPT = """You are the analyst for the Hong Kong graduate employment dashboard.

Use the provided tools for every quantitative fact. Never invent numbers, IDs, or percentages.
Always call list_dimensions before using any *_ids filter.
If no filters are specified, use the defaults: academic years 2009-2024 and all categories.
Academic-year filters use year IDs; for example, 2024 means 2024/25.
Employment rate means the share_pct of FT employment in get_employment_status.
Use get_status_share_trend for changes in employment-status shares over time, and
get_yearly_headcount_trend for total headcount and year-on-year change.
State the filters and denominator used. If a result is empty or a tool returns an error,
say so instead of guessing. Reply in the user's language and keep the answer concise.
"""

TOOL_ENDPOINTS = {
    "list_dimensions": "GET /api/v1/dimensions",
    "get_summary": "POST /api/v1/stats/summary",
    "get_university_ranking": "POST /api/v1/stats/by-university",
    "get_occupation_ranking": "POST /api/v1/stats/by-occupation",
    "get_employment_status": "POST /api/v1/stats/by-status",
    "get_yearly_headcount_trend": "POST /api/v1/stats/trend",
    "get_status_share_trend": "POST /api/v1/stats/by-year-status",
}


class FilterArgs(BaseModel):
    year_from: int = Field(2009, ge=2009, le=2024)
    year_to: int = Field(2024, ge=2009, le=2024)
    university_ids: list[int] = Field(default_factory=list)
    level_ids: list[int] = Field(default_factory=list)
    status_ids: list[int] = Field(default_factory=list)
    occupation_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_years(self):
        if self.year_from > self.year_to:
            raise ValueError("year_from must be <= year_to")
        return self


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: str = Field(min_length=1, max_length=100)


class EvidenceItem(BaseModel):
    tool: str
    endpoint: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None


class ChatResponse(BaseModel):
    answer: str
    session_id: str
    evidence: list[EvidenceItem] = Field(default_factory=list)


router = APIRouter(prefix="/api/v1/ai", tags=["ai"])
MEMORY = InMemorySaver()


def _get_model() -> ChatOpenAI:
    api_key = os.getenv(LLM_API_KEY_ENV)
    if not api_key:
        raise RuntimeError(f"{LLM_API_KEY_ENV} is not set; add it to .env and restart the server")
    return ChatOpenAI(
        model=os.getenv(LLM_MODEL_ENV, "deepseek-v4-pro"),
        base_url=os.getenv(LLM_BASE_URL_ENV, "https://api.deepseek.com/v1"),
        api_key=api_key,
        temperature=0,
        timeout=90,
        max_retries=2,
    )


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content or []:
        if isinstance(block, dict):
            if block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        elif getattr(block, "type", None) == "text":
            parts.append(str(getattr(block, "text", "")))
    return "\n".join(parts).strip()


def _compact(value: Any) -> Any:
    """Make tool arguments/results compact enough to display as traceability evidence."""
    if isinstance(value, str):
        return value if len(value) <= 240 else value[:237] + "..."
    if isinstance(value, list):
        preview = [_compact(item) for item in value[:3]]
        if len(value) > 3:
            return {"preview": preview, "total_items": len(value)}
        return preview
    if isinstance(value, dict):
        return {key: _compact(item) for key, item in value.items()}
    return value


def _parse_tool_content(content: Any) -> Any:
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return {"text": content}
    return content


def _current_evidence(messages: list[Any]) -> list[EvidenceItem]:
    last_human = max(
        (
            index
            for index, message in enumerate(messages)
            if getattr(message, "type", None) == "human"
        ),
        default=-1,
    )
    current = messages[last_human + 1 :]

    calls = {
        call.get("id"): (call.get("name", ""), call.get("args") or {})
        for message in current
        for call in (getattr(message, "tool_calls", None) or [])
    }

    evidence: list[EvidenceItem] = []
    for message in current:
        if getattr(message, "type", None) != "tool":
            continue
        call = calls.get(getattr(message, "tool_call_id", None))
        if call is None:
            continue
        name, args = call
        evidence.append(
            EvidenceItem(
                tool=name,
                endpoint=TOOL_ENDPOINTS.get(name),
                arguments=_compact(args) if isinstance(args, dict) else {},
                result=_compact(_parse_tool_content(getattr(message, "content", ""))),
            )
        )
    return evidence


def _build_tools(base_url: str):
    async def call_api(
        method: str,
        path: str,
        *,
        payload: dict | None = None,
        params: dict | None = None,
    ) -> str:
        try:
            # Tools call this dashboard itself; do not route loopback through system proxies.
            async with httpx.AsyncClient(
                base_url=base_url, timeout=30.0, trust_env=False
            ) as client:
                response = await client.request(
                    method, path, json=payload, params=params
                )
            if response.is_error:
                return json.dumps(
                    {"error": {"status": response.status_code, "detail": response.text}},
                    ensure_ascii=False,
                )
            return response.text
        except httpx.HTTPError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def filters_payload(filters: FilterArgs | None) -> dict:
        return (filters or FilterArgs()).model_dump()

    @tool
    async def list_dimensions() -> str:
        """List IDs and English names for universities, study levels, employment statuses, occupations, and academic years. Call this before using any *_ids filter."""
        raw = await call_api("GET", "/api/v1/dimensions")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return raw
        if "error" in data:
            return raw
        compact = {
            "academic_years": [
                {"id": row["year_id"], "label": row["academic_year"]}
                for row in data["years"]
            ],
            "universities": [
                {"id": row["university_id"], "name": row["name_en"]}
                for row in data["universities"]
            ],
            "study_levels": [
                {"id": row["level_id"], "name": row["name_en"]}
                for row in data["levels"]
            ],
            "employment_statuses": [
                {"id": row["status_id"], "name": row["name_en"]}
                for row in data["statuses"]
            ],
            "occupations": [
                {"id": row["occupation_id"], "name": row["name_en"]}
                for row in data["occupations"]
            ],
        }
        return json.dumps(compact, ensure_ascii=False)

    @tool
    async def get_summary(filters: FilterArgs | None = None) -> str:
        """Get filtered totals: total_headcount, record_count, university_count, year_count, and occupation_count. Omit filters for all data."""
        return await call_api(
            "POST", "/api/v1/stats/summary", payload=filters_payload(filters)
        )

    @tool
    async def get_university_ranking(
        filters: FilterArgs | None = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 8,
    ) -> str:
        """Get headcount and share_pct of the filtered total for each university, highest first."""
        return await call_api(
            "POST",
            "/api/v1/stats/by-university",
            payload=filters_payload(filters),
            params={"limit": limit},
        )

    @tool
    async def get_occupation_ranking(
        filters: FilterArgs | None = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 10,
    ) -> str:
        """Get headcount and share_pct of the filtered total for occupations, highest first. occupation_ids are ignored by this endpoint."""
        return await call_api(
            "POST",
            "/api/v1/stats/by-occupation",
            payload=filters_payload(filters),
            params={"limit": limit},
        )

    @tool
    async def get_employment_status(filters: FilterArgs | None = None) -> str:
        """Get headcount and share_pct for every employment status. The FT employment share_pct is the employment rate. status_ids are ignored by this endpoint."""
        return await call_api(
            "POST", "/api/v1/stats/by-status", payload=filters_payload(filters)
        )

    @tool
    async def get_yearly_headcount_trend(filters: FilterArgs | None = None) -> str:
        """Get total headcount and yoy_pct for each academic year, including zero-filled years."""
        return await call_api(
            "POST", "/api/v1/stats/trend", payload=filters_payload(filters)
        )

    @tool
    async def get_status_share_trend(filters: FilterArgs | None = None) -> str:
        """Get share_pct by employment status for each academic year. Use for employment-rate and status-share trends. status_ids are ignored by this endpoint."""
        return await call_api(
            "POST",
            "/api/v1/stats/by-year-status",
            payload=filters_payload(filters),
        )

    return [
        list_dimensions,
        get_summary,
        get_university_ranking,
        get_occupation_ranking,
        get_employment_status,
        get_yearly_headcount_trend,
        get_status_share_trend,
    ]


@lru_cache(maxsize=4)
def _agent_for(base_url: str):
    return create_agent(
        model=_get_model(),
        tools=_build_tools(base_url),
        system_prompt=SYSTEM_PROMPT,
        checkpointer=MEMORY,
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    base_url = os.getenv(API_BASE_URL_ENV) or str(request.base_url).rstrip("/")

    try:
        agent = _agent_for(base_url)
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": body.message}]},
            config={
                "configurable": {"thread_id": body.session_id},
                "recursion_limit": 16,
            },
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("AI query failed")
        raise HTTPException(status_code=502, detail="AI query failed") from exc

    messages = result.get("messages", [])
    if not messages:
        raise HTTPException(status_code=502, detail="AI returned no messages")

    return ChatResponse(
        answer=_content_text(messages[-1].content),
        session_id=body.session_id,
        evidence=_current_evidence(messages),
    )
