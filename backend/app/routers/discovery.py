"""Opportunity discovery radar, auto-exploration planner, and AI brief endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.services.opportunity_discovery_service import (
    DiscoveryAiBriefRequest,
    ExplorePlanRequest,
    build_explore_plan,
    build_opportunity_discovery,
    generate_discovery_ai_brief,
)
from app.services.viral_rewrite_service import (
    RewriteSimilarRequest,
    SaveRewrittenDraftRequest,
    rewrite_viral_listing,
    save_rewritten_draft,
)

v1_router = APIRouter(tags=["discovery"])


@v1_router.get("/opportunity-discovery")
def get_opportunity_discovery(
    request: Request,
    days: Annotated[int, Query(ge=1, le=30)] = 7,
) -> dict:
    return build_opportunity_discovery(request.app.state.settings.db_path, days=days)


@v1_router.post("/opportunity-discovery/explore-plan")
def post_explore_plan(
    request: Request,
    payload: ExplorePlanRequest,
) -> dict:
    return build_explore_plan(request.app.state.settings.db_path, payload)


@v1_router.post("/opportunity-discovery/ai-brief")
def post_discovery_ai_brief(
    request: Request,
    payload: DiscoveryAiBriefRequest,
) -> dict:
    return generate_discovery_ai_brief(request.app.state.settings.db_path, payload)


@v1_router.post("/opportunity-discovery/rewrite-similar")
def post_rewrite_similar_viral(
    request: Request,
    payload: RewriteSimilarRequest,
) -> dict:
    return rewrite_viral_listing(request.app.state.settings.db_path, payload)


@v1_router.post("/opportunity-discovery/save-draft", status_code=201)
def post_save_rewritten_draft(
    request: Request,
    payload: SaveRewrittenDraftRequest,
) -> dict:
    return save_rewritten_draft(request.app.state.settings.db_path, payload)
