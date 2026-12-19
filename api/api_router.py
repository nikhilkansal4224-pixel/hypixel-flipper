"""Shared HTTP request router used by both local server.py and Vercel api/index.py."""

from __future__ import annotations

import json
import time
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fast_methods import match_fast_methods
from flipper_engine import FlipperEngine, evaluate_flips
from goal_planner import build_profit_roadmap, load_item_catalog, resolve_goal_target, search_goal_items
from profile_fetcher import fetch_profile

BASE_DIR = Path(__file__).parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
ENGINE = FlipperEngine(BASE_DIR)
ITEM_CATALOG = load_item_catalog(BASE_DIR)

_PROFILE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_PROFILE_TTL_SECONDS = 60.0


def _json_response(payload: Any, status: int = HTTPStatus.OK) -> tuple[int, str, bytes]:
    return status, "application/json; charset=utf-8", json.dumps(payload).encode("utf-8")


def _resolve_profile(
    user_identifier: str | None = None,
    force_refresh: bool = False,
    runtime: str = "local",
) -> dict[str, Any]:
    """Load default bundled profile or fetch/cache a requested username/UUID."""
    cleaned = (user_identifier or "").strip()
    default_profile = ENGINE.load_profile()

    if not cleaned:
        if force_refresh:
            default_id = str(default_profile.get("uuid") or default_profile.get("username") or "").strip()
            if runtime == "local":
                return ENGINE.refresh_profile(identifier=default_id or None)
            cleaned = default_id
        else:
            return default_profile

    key = cleaned.lower().replace("-", "")
    default_keys = {
        str(default_profile.get("username") or "").lower(),
        str(default_profile.get("uuid") or "").lower().replace("-", ""),
    }

    if not force_refresh and key in default_keys:
        return default_profile

    now = time.time()
    if not force_refresh and key in _PROFILE_CACHE:
        cached_ts, cached_prof = _PROFILE_CACHE[key]
        if (now - cached_ts) < _PROFILE_TTL_SECONDS:
            return cached_prof

    if runtime == "local" and force_refresh:
        fresh = ENGINE.refresh_profile(identifier=cleaned)
    else:
        fresh = fetch_profile(cleaned)

    for cache_key in (
        key,
        str(fresh.get("username") or "").lower(),
        str(fresh.get("uuid") or "").lower().replace("-", ""),
    ):
        if cache_key:
            _PROFILE_CACHE[cache_key] = (now, fresh)
    return fresh


def handle_request(
    method: str,
    path: str,
    query_string: str = "",
    body: bytes = b"",
    runtime: str = "local",
) -> tuple[int, str, bytes]:
    """Dispatch GET/POST routes cleanly across local HTTP server and Vercel serverless."""
    qs = parse_qs(query_string or "")

    if method == "GET":
        if path in ("/", "/index.html"):
            for candidate in (FRONTEND_DIR / "index.html", BASE_DIR / "index.html"):
                if candidate.exists():
                    return HTTPStatus.OK, "text/html; charset=utf-8", candidate.read_bytes()
            return _json_response({
                "service": "Hypixel SkyBlock Craft Flipper API",
                "status": "ok",
                "runtime": runtime,
                "endpoints": ["/api/health", "/api/flips", "/api/roadmap", "/api/fast-methods", "/api/goal-items", "/api/refresh-profile"],
            })

        if path == "/config.js":
            cfg_file = FRONTEND_DIR / "config.js"
            if cfg_file.exists():
                return HTTPStatus.OK, "application/javascript; charset=utf-8", cfg_file.read_bytes()
            return HTTPStatus.OK, "application/javascript; charset=utf-8", b'window.FLIPPER_API_URL = "";\n'

        if path == "/api/health":
            return _json_response({"status": "ok", "runtime": runtime})

        if path == "/api/goal-items":
            q = qs.get("q", [""])[0]
            return _json_response({"items": search_goal_items(q, ITEM_CATALOG, limit=15)})

        if path == "/api/roadmap":
            user_param = qs.get("user", [""])[0]
            goal_type = qs.get("goal_type", ["coins"])[0]
            goal_value = qs.get("goal_value", ["100M"])[0]
            capital_mode = qs.get("capital", ["liquid"])[0]
            if capital_mode not in ("liquid", "purse"):
                capital_mode = "liquid"
            fast_craft = qs.get("fast_craft", ["0"])[0] in ("1", "true", "yes")
            include_npc_steps = qs.get("include_npc", ["1"])[0] not in ("0", "false", "no")
            force_refresh = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
            try:
                alts_count = max(0, min(5, int(qs.get("alts", ["3"])[0])))
            except ValueError:
                alts_count = 3
            step_overrides: dict[int, str] = {}
            raw_overrides = qs.get("overrides", [""])[0].strip()
            if raw_overrides:
                try:
                    parsed_ov = json.loads(raw_overrides)
                    if isinstance(parsed_ov, dict):
                        step_overrides = {int(k): str(v) for k, v in parsed_ov.items()}
                except (ValueError, TypeError):
                    pass

            try:
                profile = _resolve_profile(user_param, force_refresh=False, runtime=runtime)
                recipes_doc = ENGINE.load_recipes()
                snapshot = ENGINE.market_client.get_snapshot(force_refresh=force_refresh)
                analysis = evaluate_flips(profile, recipes_doc, snapshot, budget_mode=capital_mode, exclude_forge=True)
                goal = resolve_goal_target(goal_type, goal_value, snapshot["bazaar"], ITEM_CATALOG)
                roadmap = build_profit_roadmap(
                    profile=profile,
                    analysis=analysis,
                    bazaar_products=snapshot["bazaar"],
                    goal=goal,
                    capital_mode=capital_mode,
                    fast_craft=fast_craft,
                    include_forge=False,
                    alternatives_per_step=alts_count,
                    step_overrides=step_overrides or None,
                    include_npc_steps=include_npc_steps,
                )
                return _json_response({"profile": profile, "roadmap": roadmap, "runtime": runtime})
            except Exception as exc:  # noqa: BLE001
                return _json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/fast-methods":
            user_param = qs.get("user", [""])[0]
            budget_mode = qs.get("budget", ["liquid"])[0]
            if budget_mode not in ("liquid", "purse"):
                budget_mode = "liquid"
            try:
                profile = _resolve_profile(user_param, force_refresh=False, runtime=runtime)
                data = ENGINE.compute_dashboard_payload(
                    force_market_refresh=False, budget_mode=budget_mode, profile=profile
                )
                return _json_response(match_fast_methods(data["profile"], data["analysis"]))
            except Exception as exc:  # noqa: BLE001
                return _json_response({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

        if path == "/api/flips":
            user_param = qs.get("user", [""])[0]
            force_refresh = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
            budget_mode = qs.get("budget", ["liquid"])[0]
            if budget_mode not in ("liquid", "purse"):
                budget_mode = "liquid"
            try:
                profile = _resolve_profile(user_param, force_refresh=False, runtime=runtime)
                data = ENGINE.compute_dashboard_payload(
                    force_market_refresh=force_refresh,
                    budget_mode=budget_mode,
                    profile=profile,
                )
                data["fast_methods"] = match_fast_methods(data["profile"], data["analysis"])
                data["runtime"] = runtime
                return _json_response(data)
            except Exception as exc:  # noqa: BLE001
                return _json_response({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

        return _json_response({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    if method == "POST":
        if path == "/api/refresh-profile":
            try:
                req_json = json.loads((body or b"{}").decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return _json_response({"error": "Invalid JSON body"}, HTTPStatus.BAD_REQUEST)

            identifier = req_json.get("identifier") or qs.get("user", [""])[0]
            budget_mode = req_json.get("budget_mode", "liquid")
            if budget_mode not in ("liquid", "purse"):
                budget_mode = "liquid"

            try:
                profile = _resolve_profile(identifier, force_refresh=True, runtime=runtime)
                data = ENGINE.compute_dashboard_payload(
                    force_market_refresh=False,
                    budget_mode=budget_mode,
                    profile=profile,
                )
                data["fast_methods"] = match_fast_methods(data["profile"], data["analysis"])
                data["runtime"] = runtime
                return _json_response(data)
            except Exception as exc:  # noqa: BLE001
                return _json_response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        if path == "/api/shutdown":
            if runtime != "local":
                return _json_response({"error": "Shutdown disabled in serverless mode"}, HTTPStatus.BAD_REQUEST)
            return _json_response({"status": "stopping"})

        return _json_response({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    return _json_response({"error": "Method not allowed"}, HTTPStatus.METHOD_NOT_ALLOWED)
