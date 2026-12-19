"""Live Hypixel SkyBlock Bazaar-to-Bazaar Craft-Flip Engine.

Fetches live market data exclusively from the Hypixel Public Bazaar API,
cross-references recipes.json against profile_config.json unlocks (Collections,
Slayers, and HotM/Forge), strictly hides all locked recipes, and applies
SkyBlock Bazaar taxes, NPC arbitrage (640 daily cap), and volume guardrails.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

BAZAAR_URL = "https://api.hypixel.net/v2/skyblock/bazaar"
ITEMS_URL = "https://api.hypixel.net/v2/resources/skyblock/items"
DAILY_NPC_SELL_LIMIT = 200_000_000.0
USER_AGENT = "HypixelSkyblockCraftFlipper/3.0 (+http://localhost:8765)"

# Standard Hub NPC daily-limited (640/day) shop items for NPC -> Bazaar flipping
HUB_NPC_ITEMS: dict[str, dict[str, Any]] = {
    "COBBLESTONE": {"name": "Cobblestone", "price": 2.0, "merchant": "Builder (2c) / Mine Merchant (3c)", "daily_cap": 640},
    "COAL": {"name": "Coal", "price": 4.0, "merchant": "Mine Merchant", "daily_cap": 640},
    "IRON_INGOT": {"name": "Iron Ingot", "price": 5.5, "merchant": "Mine Merchant", "daily_cap": 640},
    "GOLD_INGOT": {"name": "Gold Ingot", "price": 6.0, "merchant": "Mine Merchant", "daily_cap": 640},
    "SAND": {"name": "Sand", "price": 2.0, "merchant": "Builder", "daily_cap": 640},
    "GRAVEL": {"name": "Gravel", "price": 3.0, "merchant": "Pat / Builder", "daily_cap": 640},
    "FLINT": {"name": "Flint", "price": 6.0, "merchant": "Pat (Graveyard)", "daily_cap": 640},
    "ICE": {"name": "Ice", "price": 1.0, "merchant": "Builder", "daily_cap": 640},
    "PACKED_ICE": {"name": "Packed Ice", "price": 9.0, "merchant": "Builder", "daily_cap": 640},
    "QUARTZ": {"name": "Nether Quartz", "price": 4.0, "merchant": "Builder", "daily_cap": 640},
    "ROTTEN_FLESH": {"name": "Rotten Flesh", "price": 8.0, "merchant": "Combat Merchant (Adventurer)", "daily_cap": 640},
    "BONE": {"name": "Bone", "price": 8.0, "merchant": "Combat Merchant (Adventurer)", "daily_cap": 640},
    "STRING": {"name": "String", "price": 10.0, "merchant": "Combat Merchant (Adventurer)", "daily_cap": 640},
    "SULPHUR": {"name": "Gunpowder", "price": 10.0, "merchant": "Combat Merchant / Alchemist", "daily_cap": 640},
    "SLIME_BALL": {"name": "Slimeball", "price": 14.0, "merchant": "Combat Merchant (Adventurer)", "daily_cap": 640},
    "NETHER_STALK": {"name": "Nether Wart", "price": 30.0, "merchant": "Alchemist", "daily_cap": 640},
    "LOG": {"name": "Oak Wood", "price": 5.0, "merchant": "Lumber Merchant", "daily_cap": 640},
    "LOG:1": {"name": "Spruce Wood", "price": 5.0, "merchant": "Lumber Merchant", "daily_cap": 640},
    "LOG:2": {"name": "Birch Wood", "price": 5.0, "merchant": "Lumber Merchant", "daily_cap": 640},
    "LOG:3": {"name": "Jungle Wood", "price": 5.0, "merchant": "Lumber Merchant", "daily_cap": 640},
    "LOG_2": {"name": "Acacia Wood", "price": 5.0, "merchant": "Lumber Merchant", "daily_cap": 640},
    "LOG_2:1": {"name": "Dark Oak Wood", "price": 5.0, "merchant": "Lumber Merchant", "daily_cap": 640},
}


def compute_bazaar_tax(sell_price: float, tax_rate: float) -> dict[str, float]:
    """Calculate SkyBlock Bazaar sell tax (1.25% base or 1.125% at max upgrade)."""
    if sell_price <= 0:
        return {"tax_rate": tax_rate, "total_fee": 0.0}
    return {"tax_rate": tax_rate, "total_fee": round(sell_price * tax_rate, 2)}


UNSTACKABLE_MATERIALS = frozenset({
    "LAVA_BUCKET", "WATER_BUCKET", "MILK_BUCKET", "POTION", "CAKE",
    "CARROT_STICK", "ENCHANTED_BOOK", "FISHING_ROD",
})
UNSTACKABLE_CATEGORIES = frozenset({"ABILITY_SCROLL", "PET_ITEM", "REFORGE_STONE"})
STACK_16_MATERIALS = frozenset({"SNOW_BALL", "ENDER_PEARL", "EGG"})


def _infer_stack_info(item: dict[str, Any]) -> tuple[bool, int]:
    """Return (is_stackable, max_stack_size) from Hypixel SkyBlock item metadata."""
    iid = str(item.get("id") or "").strip().upper()
    mat = str(item.get("material") or "").strip().upper()
    cat = str(item.get("category") or "").strip().upper()

    if (
        bool(item.get("unstackable"))
        or iid.startswith(("FLAWLESS_", "PERFECT_", "ENCHANTMENT_"))
        or cat in UNSTACKABLE_CATEGORIES
        or mat in UNSTACKABLE_MATERIALS
    ):
        return False, 1
    if mat in STACK_16_MATERIALS:
        return True, 16
    return True, 64


class MarketDataClient:
    """Fetches and caches live Hypixel Public Bazaar and SkyBlock Items snapshots."""

    def __init__(self, cache_ttl_seconds: int = 30, items_ttl_seconds: int = 3600) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self.items_ttl_seconds = items_ttl_seconds
        self._cache: dict[str, Any] | None = None
        self._cache_ts: float = 0.0
        self._items_cache: dict[str, dict[str, Any]] | None = None
        self._items_ts: float = 0.0
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

    def _get_items_npc_map(self, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
        now = time.time()
        if not force_refresh and self._items_cache is not None and (now - self._items_ts) < self.items_ttl_seconds:
            return self._items_cache

        resp = self._session.get(ITEMS_URL, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("success"):
            raise RuntimeError("Hypixel Items API returned success=false")

        npc_map: dict[str, dict[str, Any]] = {}
        for item in payload.get("items") or []:
            iid = str(item.get("id") or "").strip()
            npc_sell = float(item.get("npc_sell_price") or 0.0)
            if iid and npc_sell > 0:
                stackable, max_stack = _infer_stack_info(item)
                npc_map[iid] = {
                    "id": iid,
                    "name": str(item.get("name") or iid.replace("_", " ").title()),
                    "npc_sell_price": npc_sell,
                    "stackable": stackable,
                    "max_stack_size": max_stack,
                }
        self._items_cache = npc_map
        self._items_ts = now
        return npc_map

    def get_snapshot(self, force_refresh: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force_refresh and self._cache is not None and (now - self._cache_ts) < self.cache_ttl_seconds:
            return self._cache

        resp = self._session.get(BAZAAR_URL, timeout=15)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("success"):
            raise RuntimeError("Hypixel Bazaar API returned success=false")

        items_npc = self._get_items_npc_map(force_refresh=False)
        snapshot = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "bazaar": payload.get("products") or {},
            "items_npc": items_npc,
        }
        self._cache = snapshot
        self._cache_ts = now
        return snapshot


def _bazaar_prices(product: dict[str, Any], qty: int = 1) -> dict[str, float]:
    """Return buy_order, insta_buy (depth-walked), sell_offer, insta_sell, and weekly volume."""
    qs = product.get("quick_status") or {}
    buy_summary = product.get("buy_summary") or []   # Sell offers (paid on insta-buy)
    sell_summary = product.get("sell_summary") or []  # Buy orders (received on insta-sell)

    top_buy_order = float(sell_summary[0]["pricePerUnit"]) if sell_summary else float(qs.get("sellPrice") or 0.0)
    top_sell_offer = float(buy_summary[0]["pricePerUnit"]) if buy_summary else float(qs.get("buyPrice") or 0.0)

    buy_order_unit = round(top_buy_order + 0.1, 1) if top_buy_order > 0 else float(qs.get("sellPrice") or 0.0)
    sell_offer_unit = round(max(0.1, top_sell_offer - 0.1), 1) if top_sell_offer > 0 else float(qs.get("buyPrice") or 0.0)

    if buy_summary and qty > 0:
        remaining = qty
        cost_acc = 0.0
        for level in buy_summary:
            take = min(remaining, int(level.get("amount") or 0))
            cost_acc += take * float(level.get("pricePerUnit") or 0.0)
            remaining -= take
            if remaining <= 0:
                break
        if remaining > 0:
            fallback_p = float(buy_summary[-1].get("pricePerUnit") or qs.get("buyPrice") or 0.0)
            cost_acc += remaining * fallback_p
        insta_buy_unit = cost_acc / qty
    else:
        insta_buy_unit = float(qs.get("buyPrice") or 0.0)

    return {
        "buy_order_unit": buy_order_unit,
        "insta_buy_unit": insta_buy_unit,
        "sell_offer_unit": sell_offer_unit,
        "insta_sell_unit": top_buy_order,
        "buy_moving_week": int(qs.get("buyMovingWeek") or 0),
        "sell_moving_week": int(qs.get("sellMovingWeek") or 0),
    }


def _is_recipe_unlocked(reqs: dict[str, Any], profile: dict[str, Any]) -> bool:
    """Strictly verify Collection tiers, Slayer levels, Skills, Bestiary, and HotM/Forge unlocks."""
    collections = profile.get("collections") or {}
    slayers = profile.get("slayers") or {}
    mining = profile.get("mining") or {}
    skills = profile.get("skills") or {}
    bestiary = profile.get("bestiary_kills") or {}

    for col_id, req_tier in (reqs.get("collection") or {}).items():
        if int(collections.get(col_id, 0)) < int(req_tier):
            return False

    for boss, req_lvl in (reqs.get("slayer") or {}).items():
        if int((slayers.get(boss) or {}).get("level") or 0) < int(req_lvl):
            return False

    for skill_name, req_lvl in (reqs.get("skill") or {}).items():
        if int(skills.get(skill_name, 0)) < int(req_lvl):
            return False

    bestiary_any = reqs.get("bestiary_any") or []
    if bestiary_any:
        if not any(int(bestiary.get(mob, 0)) > 0 for mob in bestiary_any):
            return False

    req_hotm = int(reqs.get("hotm") or 0)
    if req_hotm > 0 and int(mining.get("hotm_level") or 0) < req_hotm:
        return False

    if reqs.get("forge") and not mining.get("forge_unlocked", False):
        return False

    return True


def evaluate_bz_to_npc(
    snapshot: dict[str, Any],
    budget: float,
    daily_sell_limit: float = DAILY_NPC_SELL_LIMIT,
) -> dict[str, Any]:
    """Compute zero-tax Bazaar -> NPC flips (Insta-Buy and Buy-Order) capped at 200M/day."""
    bazaar = snapshot.get("bazaar") or {}
    items_npc = snapshot.get("items_npc") or {}
    flips: list[dict[str, Any]] = []

    for iid, item_info in items_npc.items():
        prod = bazaar.get(iid)
        if not prod:
            continue

        npc_sell = float(item_info["npc_sell_price"])
        if npc_sell <= 0:
            continue

        buy_summary = prod.get("buy_summary") or []
        sell_summary = prod.get("sell_summary") or []
        qs = prod.get("quick_status") or {}

        insta_buy_price = float(buy_summary[0]["pricePerUnit"]) if buy_summary else None
        insta_buy_top_depth = int(buy_summary[0].get("amount") or 0) if buy_summary else 0
        buy_order_price = float(sell_summary[0]["pricePerUnit"]) if sell_summary else (
            float(qs["sellPrice"]) if float(qs.get("sellPrice") or 0) > 0 else None
        )

        insta_profit_each = (npc_sell - insta_buy_price) if (insta_buy_price is not None and insta_buy_price > 0) else None
        order_profit_each = (npc_sell - buy_order_price) if (buy_order_price is not None and buy_order_price > 0) else None

        has_insta = insta_profit_each is not None and insta_profit_each > 0
        has_order = order_profit_each is not None and order_profit_each > 0
        if not has_insta and not has_order:
            continue

        max_qty_200m = int(daily_sell_limit // npc_sell) if npc_sell > 0 else 0

        max_qty_insta = 0
        batch_profit_insta = 0.0
        insta_roi_pct = 0.0
        if has_insta and insta_buy_price:
            max_aff_insta = int(budget // insta_buy_price)
            max_qty_insta = min(max_aff_insta, max_qty_200m)
            batch_profit_insta = max_qty_insta * float(insta_profit_each)
            insta_roi_pct = (float(insta_profit_each) / insta_buy_price) * 100.0

        max_qty_order = 0
        batch_profit_order = 0.0
        order_roi_pct = 0.0
        if has_order and buy_order_price:
            max_aff_order = int(budget // buy_order_price)
            max_qty_order = min(max_aff_order, max_qty_200m)
            batch_profit_order = max_qty_order * float(order_profit_each)
            order_roi_pct = (float(order_profit_each) / buy_order_price) * 100.0

        buy_wk = int(qs.get("buyMovingWeek") or 0)
        sell_wk = int(qs.get("sellMovingWeek") or 0)
        stackable = bool(item_info.get("stackable", True))
        max_stack = int(item_info.get("max_stack_size") or 64)
        per_inv_cap = 35 * max_stack
        best_qty_for_trips = max_qty_insta if has_insta else max_qty_order
        inv_trips = ((best_qty_for_trips + per_inv_cap - 1) // per_inv_cap) if best_qty_for_trips > 0 else 0

        flips.append({
            "item_id": iid,
            "name": item_info["name"],
            "stackable": stackable,
            "max_stack_size": max_stack,
            "inv_trips": inv_trips,
            "npc_sell_price": round(npc_sell, 1),
            "bz_insta_buy_price": round(insta_buy_price, 1) if insta_buy_price is not None else None,
            "bz_buy_order_price": round(buy_order_price, 1) if buy_order_price is not None else None,
            "insta_buy_available": insta_buy_top_depth,
            "insta_buy_profit_each": round(insta_profit_each, 2) if insta_profit_each is not None else None,
            "buy_order_profit_each": round(order_profit_each, 2) if order_profit_each is not None else None,
            "insta_roi_pct": round(insta_roi_pct, 2),
            "order_roi_pct": round(order_roi_pct, 2),
            "max_qty_200m_cap": max_qty_200m,
            "max_qty_insta": max_qty_insta,
            "max_qty_order": max_qty_order,
            "total_batch_profit_insta": round(batch_profit_insta, 1),
            "total_batch_profit_order": round(batch_profit_order, 1),
            "instant_profitable": has_insta,
            "order_profitable": has_order,
            "buy_moving_week": buy_wk,
            "sell_moving_week": sell_wk,
            "daily_volume": int((buy_wk + sell_wk) / 14),
        })

    # Prioritize instant zero-risk flips first, then highest batch profit
    flips.sort(
        key=lambda x: (
            x["instant_profitable"],
            x["total_batch_profit_insta"] if x["instant_profitable"] else x["total_batch_profit_order"],
            x["insta_buy_profit_each"] or x["buy_order_profit_each"] or 0.0,
        ),
        reverse=True,
    )

    instant_count = sum(1 for x in flips if x["instant_profitable"])
    order_count = sum(1 for x in flips if x["order_profitable"])
    top_insta = next((x for x in flips if x["instant_profitable"]), None)
    top_order = max(flips, key=lambda x: x["total_batch_profit_order"], default=None)

    return {
        "summary": {
            "total_profitable": len(flips),
            "instant_profitable_count": instant_count,
            "order_profitable_count": order_count,
            "daily_npc_sell_limit": daily_sell_limit,
            "top_instant_item": top_insta["name"] if top_insta else None,
            "top_instant_batch_profit": top_insta["total_batch_profit_insta"] if top_insta else 0.0,
            "top_order_item": top_order["name"] if top_order else None,
            "top_order_batch_profit": top_order["total_batch_profit_order"] if top_order else 0.0,
        },
        "items": flips,
    }


def _price_recipe_ingredients(
    ingredients: list[dict[str, Any]],
    bazaar: dict[str, Any],
    npc_prices: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Price all Bazaar inputs for a recipe, including NPC buyout savings and 15% 7-day liquidity caps."""
    if not ingredients or not all(ing["item_id"] in bazaar for ing in ingredients):
        return None

    buy_order_cost = 0.0
    insta_buy_cost = 0.0
    npc_assisted_cost = 0.0
    npc_notes: list[str] = []
    npc_max_crafts_daily: int | None = None
    ingredient_breakdown: list[dict[str, Any]] = []
    input_safe_daily_crafts: int | None = None
    min_input_daily_volume: int | None = None
    low_input_flags: list[dict[str, str]] = []

    for ing in ingredients:
        iid = ing["item_id"]
        qty = max(1, int(ing["qty"]))
        bp = _bazaar_prices(bazaar[iid], qty=qty)
        bo_unit = bp["buy_order_unit"]
        ib_unit = bp["insta_buy_unit"]
        if bo_unit <= 0 or ib_unit <= 0:
            return None

        bo_total = bo_unit * qty
        ib_total = ib_unit * qty
        buy_order_cost += bo_total
        insta_buy_cost += ib_total

        buy_wk = bp["buy_moving_week"]
        sell_wk = bp["sell_moving_week"]
        ing_daily_vol = int((buy_wk + sell_wk) / 14)
        min_input_daily_volume = ing_daily_vol if min_input_daily_volume is None else min(min_input_daily_volume, ing_daily_vol)

        ing_daily_tight = min(buy_wk, sell_wk) / 7.0
        ing_cap = int((ing_daily_tight * 0.15) // qty) if ing_daily_tight > 0 else 0
        input_safe_daily_crafts = ing_cap if input_safe_daily_crafts is None else min(input_safe_daily_crafts, ing_cap)

        if buy_wk < 500 or sell_wk < 500:
            low_input_flags.append({
                "code": "LOW_BZ_VOLUME",
                "severity": "hard",
                "message": f"Low Bazaar weekly input volume for {ing['name']} (buyWk={buy_wk:,}, sellWk={sell_wk:,})",
            })

        npc_entry = npc_prices.get(iid)
        npc_unit_val = None
        if npc_entry and float(npc_entry["price"]) < bo_unit:
            npc_p = float(npc_entry["price"])
            cap = int(npc_entry.get("daily_cap") or 640)
            npc_units = min(qty, cap)
            bz_units = max(0, qty - cap)
            npc_assisted_cost += (npc_units * npc_p) + (bz_units * bo_unit)
            npc_unit_val = npc_p
            crafts_per_day = cap // qty
            npc_max_crafts_daily = (
                crafts_per_day if npc_max_crafts_daily is None else min(npc_max_crafts_daily, crafts_per_day)
            )
            npc_notes.append(
                f"{ing['name']}: {npc_p:.1f}c at {npc_entry['merchant']} vs {bo_unit:.1f}c BZ (640/day cap)"
            )
        else:
            npc_assisted_cost += bo_total

        ingredient_breakdown.append({
            "item_id": iid,
            "name": ing["name"],
            "qty": qty,
            "source": "NPC + BZ" if npc_unit_val is not None else "Bazaar",
            "buy_order_unit": round(bo_unit, 2),
            "insta_buy_unit": round(ib_unit, 2),
            "buy_order_total": round(bo_total, 1),
            "insta_buy_total": round(ib_total, 1),
            "npc_unit": npc_unit_val,
        })

    if buy_order_cost <= 0:
        return None

    npc_used = len(npc_notes) > 0 and npc_assisted_cost < buy_order_cost
    return {
        "buy_order_cost": buy_order_cost,
        "insta_buy_cost": insta_buy_cost,
        "npc_assisted_cost": npc_assisted_cost,
        "npc_used": npc_used,
        "npc_notes": npc_notes,
        "npc_max_crafts_daily": npc_max_crafts_daily,
        "ingredient_breakdown": ingredient_breakdown,
        "input_safe_daily_crafts": max(0, input_safe_daily_crafts or 0),
        "min_input_daily_volume": min_input_daily_volume or 0,
        "low_input_flags": low_input_flags,
    }


def evaluate_craft_to_npc(
    profile: dict[str, Any],
    recipes_doc: dict[str, Any],
    snapshot: dict[str, Any],
    budget: float,
    daily_sell_limit: float = DAILY_NPC_SELL_LIMIT,
    exclude_forge: bool = True,
) -> dict[str, Any]:
    """Evaluate unlocked crafts where Bazaar materials are crafted and sold tax-free to NPCs."""
    bazaar = snapshot.get("bazaar") or {}
    items_npc = snapshot.get("items_npc") or {}
    npc_prices: dict[str, dict[str, Any]] = recipes_doc.get("npc_prices") or {}
    all_recipes = recipes_doc.get("recipes") or []

    flips: list[dict[str, Any]] = []
    for recipe in all_recipes:
        if exclude_forge and recipe.get("recipe_type") == "forge":
            continue
        if not _is_recipe_unlocked(recipe.get("requirements") or {}, profile):
            continue

        rid = recipe["id"]
        out_id = recipe.get("output_id") or rid
        item_info = items_npc.get(out_id)
        if not item_info:
            continue
        npc_sell_each = float(item_info.get("npc_sell_price") or 0.0)
        if npc_sell_each <= 0:
            continue

        priced = _price_recipe_ingredients(recipe.get("ingredients") or [], bazaar, npc_prices)
        if not priced:
            continue

        output_qty = max(1, int(recipe.get("output_qty") or 1))
        npc_sell_total = npc_sell_each * output_qty
        bo_cost = priced["buy_order_cost"]
        ib_cost = priced["insta_buy_cost"]

        bo_profit = npc_sell_total - bo_cost
        ib_profit = npc_sell_total - ib_cost
        has_order = bo_profit > 0
        has_insta = ib_profit > 0
        if not has_order and not has_insta:
            continue

        bo_roi = (bo_profit / bo_cost) * 100.0
        ib_roi = (ib_profit / ib_cost) * 100.0 if ib_cost > 0 else 0.0

        npc_used = priced["npc_used"]
        npc_assisted_cost = priced["npc_assisted_cost"]
        npc_profit = (npc_sell_total - npc_assisted_cost) if npc_used else bo_profit
        npc_roi = (npc_profit / npc_assisted_cost) * 100.0 if (npc_used and npc_assisted_cost > 0) else bo_roi

        max_crafts_200m = int(daily_sell_limit // npc_sell_total) if npc_sell_total > 0 else 0
        max_crafts_budget = min(int(budget // bo_cost), max_crafts_200m) if bo_cost > 0 else 0
        max_crafts_fast = min(int(budget // ib_cost), max_crafts_200m) if ib_cost > 0 else 0
        safe_daily_crafts = min(priced["input_safe_daily_crafts"], max_crafts_200m)
        max_safe_crafts = min(max_crafts_budget, safe_daily_crafts)
        max_safe_crafts_fast = min(max_crafts_fast, safe_daily_crafts)

        flags = priced["low_input_flags"]
        is_safe = len(flags) == 0
        affordable = bo_cost <= budget

        stackable = bool(item_info.get("stackable", True))
        max_stack = int(item_info.get("max_stack_size") or 64)
        per_inv_cap = 35 * max_stack
        ref_crafts = max_safe_crafts if max_safe_crafts > 0 else max_crafts_budget
        out_items_ref = ref_crafts * output_qty
        inv_trips = ((out_items_ref + per_inv_cap - 1) // per_inv_cap) if out_items_ref > 0 else 0

        min_daily_vol = priced["min_input_daily_volume"]
        flips.append({
            "id": rid,
            "output_id": out_id,
            "output_qty": output_qty,
            "name": recipe["name"],
            "category": recipe["category"],
            "recipe_type": recipe.get("recipe_type", "crafting"),
            "sell_channel": "npc",
            "in_bazaar": out_id in bazaar,
            "unlocked": True,
            "affordable": affordable,
            "is_safe": is_safe,
            "flags": flags,
            "stackable": stackable,
            "max_stack_size": max_stack,
            "inv_trips": inv_trips,
            "npc_sell_each": round(npc_sell_each, 1),
            "npc_sell_price": round(npc_sell_total, 1),
            "buy_order_cost": round(bo_cost, 1),
            "buy_order_profit": round(bo_profit, 1),
            "buy_order_roi": round(bo_roi, 2),
            "insta_buy_cost": round(ib_cost, 1),
            "insta_buy_profit": round(ib_profit, 1),
            "insta_buy_roi": round(ib_roi, 2),
            "order_profitable": has_order,
            "instant_profitable": has_insta,
            "max_crafts_200m_cap": max_crafts_200m,
            "max_crafts_with_budget": max_crafts_budget,
            "max_crafts_fast": max_crafts_fast,
            "safe_daily_crafts": safe_daily_crafts,
            "max_safe_crafts": max_safe_crafts,
            "max_safe_crafts_fast": max_safe_crafts_fast,
            "max_profit_budget": round(max_crafts_budget * bo_profit, 1),
            "max_fast_profit_budget": round(max_crafts_fast * ib_profit, 1),
            "max_safe_profit": round(max_safe_crafts * bo_profit, 1),
            "max_safe_fast_profit": round(max_safe_crafts_fast * ib_profit, 1),
            "npc_arbitrage": {
                "beneficial": npc_used,
                "assisted_cost": round(npc_assisted_cost, 1),
                "assisted_profit": round(npc_profit, 1),
                "assisted_roi": round(npc_roi, 2),
                "savings": round(bo_cost - npc_assisted_cost, 1) if npc_used else 0.0,
                "max_crafts_daily_cap": priced["npc_max_crafts_daily"],
                "notes": priced["npc_notes"],
            },
            "daily_volume": min_daily_vol,
            "volume_label": f"{min_daily_vol:,}/day in",
            "ingredients": priced["ingredient_breakdown"],
        })

    flips.sort(
        key=lambda r: (
            r["affordable"] and r["is_safe"],
            r["max_safe_profit"],
            r["buy_order_profit"],
        ),
        reverse=True,
    )

    instant_items = [x for x in flips if x["instant_profitable"]]
    top_safe = next((x for x in flips if x["affordable"] and x["is_safe"] and x["max_safe_profit"] > 0), flips[0] if flips else None)
    top_insta = max(instant_items, key=lambda x: (x["affordable"] and x["is_safe"], x["max_safe_fast_profit"], x["insta_buy_profit"]), default=None)

    return {
        "summary": {
            "total_profitable": len(flips),
            "instant_profitable_count": len(instant_items),
            "order_profitable_count": sum(1 for x in flips if x["order_profitable"]),
            "non_bazaar_profitable_count": sum(1 for x in flips if not x["in_bazaar"]),
            "daily_npc_sell_limit": daily_sell_limit,
            "top_item": top_safe["name"] if top_safe else None,
            "top_max_safe_profit": top_safe["max_safe_profit"] if top_safe else 0.0,
            "top_profit_per_craft": top_safe["buy_order_profit"] if top_safe else 0.0,
            "top_instant_item": top_insta["name"] if top_insta else None,
            "top_instant_safe_profit": top_insta["max_safe_fast_profit"] if top_insta else 0.0,
        },
        "items": flips,
    }


def evaluate_flips(
    profile: dict[str, Any],
    recipes_doc: dict[str, Any],
    snapshot: dict[str, Any],
    budget_mode: str = "liquid",
    exclude_forge: bool = True,
) -> dict[str, Any]:
    """Evaluate unlocked Bazaar-to-Bazaar craft flips for the active player profile."""
    economy = profile.get("economy") or {}
    purse = float(economy.get("purse") or 0.0)
    total_liquid = float(economy.get("total_liquid_coins") or purse)
    budget = purse if budget_mode == "purse" else total_liquid

    bz_tax_rate = float((profile.get("upgrades") or {}).get("bazaar_tax_rate") or 0.0125)
    mining = profile.get("mining") or {}
    quick_forge_lvl = int(mining.get("quick_forge_level") or 0)
    quick_forge_red = float(mining.get("quick_forge_reduction") or round(min(20, max(0, quick_forge_lvl)) * 0.015, 4))
    bazaar = snapshot["bazaar"]
    npc_prices: dict[str, dict[str, Any]] = recipes_doc.get("npc_prices") or {}
    all_recipes = recipes_doc.get("recipes") or []

    results: list[dict[str, Any]] = []
    locked_hidden_count = 0
    unpriced_skipped_count = 0

    for recipe in all_recipes:
        # Strictly exclude Forge timers when operating in fast/active money-making mode
        if exclude_forge and recipe.get("recipe_type") == "forge":
            continue

        rid = recipe["id"]
        out_id = recipe.get("output_id") or rid
        output_qty = max(1, int(recipe.get("output_qty") or 1))
        ingredients = recipe.get("ingredients") or []

        # Strict Bazaar-to-Bazaar enforcement: output and all inputs must exist on Bazaar
        if out_id not in bazaar or not ingredients or not all(ing["item_id"] in bazaar for ing in ingredients):
            if out_id in bazaar:
                unpriced_skipped_count += 1
            continue

        # Strictly filter out locked recipes before calculation or output
        if not _is_recipe_unlocked(recipe.get("requirements") or {}, profile):
            locked_hidden_count += 1
            continue

        priced = _price_recipe_ingredients(ingredients, bazaar, npc_prices)
        if not priced:
            unpriced_skipped_count += 1
            continue

        buy_order_cost = priced["buy_order_cost"]
        insta_buy_cost = priced["insta_buy_cost"]
        npc_assisted_cost = priced["npc_assisted_cost"]
        npc_notes = priced["npc_notes"]
        npc_max_crafts_daily = priced["npc_max_crafts_daily"]
        ingredient_breakdown = priced["ingredient_breakdown"]

        out_bp = _bazaar_prices(bazaar[out_id], qty=output_qty)
        sell_price = out_bp["sell_offer_unit"] * output_qty
        insta_sell_price = out_bp["insta_sell_unit"] * output_qty
        if sell_price <= 0:
            unpriced_skipped_count += 1
            continue

        daily_volume = int((out_bp["sell_moving_week"] + out_bp["buy_moving_week"]) / 14)
        flags: list[dict[str, str]] = []
        if out_bp["sell_moving_week"] < 500 or out_bp["buy_moving_week"] < 500:
            flags.append({
                "code": "LOW_BZ_VOLUME",
                "severity": "hard",
                "message": f"Low Bazaar weekly volume (buyWk={out_bp['buy_moving_week']:,}, sellWk={out_bp['sell_moving_week']:,})",
            })

        tax_info = compute_bazaar_tax(sell_price, bz_tax_rate)
        total_fee = float(tax_info["total_fee"])
        net_after_tax = sell_price - total_fee

        bo_profit = net_after_tax - buy_order_cost
        bo_roi = (bo_profit / buy_order_cost) * 100.0
        ib_profit = net_after_tax - insta_buy_cost
        ib_roi = (ib_profit / insta_buy_cost) * 100.0 if insta_buy_cost > 0 else 0.0

        npc_used = priced["npc_used"]
        npc_profit = (net_after_tax - npc_assisted_cost) if npc_used else bo_profit
        npc_roi = (npc_profit / npc_assisted_cost) * 100.0 if (npc_used and npc_assisted_cost > 0) else bo_roi

        insta_sell_profit = None
        if insta_sell_price > 0:
            is_tax = compute_bazaar_tax(insta_sell_price, bz_tax_rate)["total_fee"]
            insta_sell_profit = round((insta_sell_price - is_tax) - buy_order_cost, 1)

        hard_flags = [f for f in flags if f["severity"] == "hard"]
        affordable = buy_order_cost <= budget
        max_crafts = int(budget // buy_order_cost) if buy_order_cost > 0 else 0
        max_crafts_fast = int(budget // insta_buy_cost) if insta_buy_cost > 0 else 0

        # Liquidity-safe daily craft limit (15% of tighter 7-day moving volume across output & inputs)
        out_daily_tight = min(out_bp["buy_moving_week"], out_bp["sell_moving_week"]) / 7.0
        out_safe_daily = int((out_daily_tight * 0.15) // output_qty) if out_daily_tight > 0 else 0
        safe_daily_crafts = max(0, min(out_safe_daily, priced["input_safe_daily_crafts"]))

        max_safe_crafts = min(max_crafts, safe_daily_crafts)
        max_safe_crafts_fast = min(max_crafts_fast, safe_daily_crafts)
        max_profit_budget = round(max_crafts * bo_profit, 1)
        max_fast_profit_budget = round(max_crafts_fast * ib_profit, 1)
        max_safe_profit = round(max_safe_crafts * bo_profit, 1)
        max_safe_fast_profit = round(max_safe_crafts_fast * ib_profit, 1)

        base_forge_hours = recipe.get("forge_hours")
        eff_forge_hours = (
            round(max(0.01, float(base_forge_hours) * (1.0 - quick_forge_red)), 2)
            if base_forge_hours is not None
            else None
        )
        profit_per_forge_hr = (
            round(bo_profit / eff_forge_hours, 1)
            if eff_forge_hours and eff_forge_hours > 0
            else None
        )

        results.append({
            "id": rid,
            "output_id": out_id,
            "output_qty": output_qty,
            "name": recipe["name"],
            "category": recipe["category"],
            "recipe_type": recipe.get("recipe_type", "crafting"),
            "sell_channel": "bazaar",
            "forge_hours": base_forge_hours,
            "effective_forge_hours": eff_forge_hours,
            "profit_per_forge_hour": profit_per_forge_hr,
            "unlocked": True,
            "affordable": affordable,
            "max_crafts_with_budget": max_crafts,
            "max_crafts_fast": max_crafts_fast,
            "safe_daily_crafts": safe_daily_crafts,
            "max_safe_crafts": max_safe_crafts,
            "max_profit_budget": max_profit_budget,
            "max_fast_profit_budget": max_fast_profit_budget,
            "max_safe_profit": max_safe_profit,
            "max_safe_fast_profit": max_safe_fast_profit,
            "is_safe": len(hard_flags) == 0,
            "flags": flags,
            "sell_price": round(sell_price, 1),
            "taxes_and_fees": round(total_fee, 1),
            "tax_breakdown": tax_info,
            "net_after_tax": round(net_after_tax, 1),
            "buy_order_cost": round(buy_order_cost, 1),
            "buy_order_profit": round(bo_profit, 1),
            "buy_order_roi": round(bo_roi, 2),
            "insta_buy_cost": round(insta_buy_cost, 1),
            "insta_buy_profit": round(ib_profit, 1),
            "insta_buy_roi": round(ib_roi, 2),
            "insta_sell_profit": insta_sell_profit,
            "npc_arbitrage": {
                "beneficial": npc_used,
                "assisted_cost": round(npc_assisted_cost, 1),
                "assisted_profit": round(npc_profit, 1),
                "assisted_roi": round(npc_roi, 2),
                "savings": round(buy_order_cost - npc_assisted_cost, 1) if npc_used else 0.0,
                "max_crafts_daily_cap": npc_max_crafts_daily,
                "notes": npc_notes,
            },
            "daily_volume": daily_volume,
            "volume_label": f"{daily_volume:,}/day BZ",
            "ingredients": ingredient_breakdown,
        })

    results.sort(key=lambda r: (r["affordable"] and r["is_safe"], r["buy_order_profit"]), reverse=True)

    # Standalone daily NPC-to-Bazaar Arbitrage (640 daily cap per Hub NPC item)
    combined_npc_buy = dict(HUB_NPC_ITEMS)
    for k, v in npc_prices.items():
        if k not in combined_npc_buy:
            combined_npc_buy[k] = v

    npc_arb_list: list[dict[str, Any]] = []
    for item_id, info in combined_npc_buy.items():
        if item_id not in bazaar:
            continue
        bp = _bazaar_prices(bazaar[item_id], qty=1)
        npc_cost = float(info["price"])
        cap = int(info.get("daily_cap") or 640)
        bz_sell_offer = bp["sell_offer_unit"]
        bz_insta_sell = bp["insta_sell_unit"]
        net_offer_unit = bz_sell_offer * (1.0 - bz_tax_rate)
        net_insta_unit = bz_insta_sell * (1.0 - bz_tax_rate)
        profit_offer_unit = net_offer_unit - npc_cost
        profit_insta_unit = net_insta_unit - npc_cost
        total_daily_cost = npc_cost * cap
        daily_profit_offer = profit_offer_unit * cap
        daily_profit_insta = profit_insta_unit * cap
        roi = (profit_offer_unit / npc_cost) * 100.0 if npc_cost > 0 else 0.0
        npc_arb_list.append({
            "item_id": item_id,
            "name": info.get("name") or item_id.replace("_", " ").title(),
            "merchant": info["merchant"],
            "npc_price": npc_cost,
            "bz_sell_offer": round(bz_sell_offer, 1),
            "bz_insta_sell": round(bz_insta_sell, 1),
            "daily_cap": cap,
            "daily_cost": round(total_daily_cost, 1),
            "daily_profit": round(daily_profit_offer, 1),
            "daily_profit_insta": round(daily_profit_insta, 1),
            "roi_pct": round(roi, 2),
            "profitable": daily_profit_offer > 0,
            "insta_profitable": daily_profit_insta > 0,
        })
    npc_arb_list.sort(key=lambda x: x["daily_profit"], reverse=True)

    profitable_npc_buys = [x for x in npc_arb_list if x["profitable"]]
    npc_to_bz_summary = {
        "total_tracked": len(npc_arb_list),
        "profitable_count": len(profitable_npc_buys),
        "total_daily_cost": round(sum(x["daily_cost"] for x in profitable_npc_buys), 1),
        "total_daily_profit_offer": round(sum(x["daily_profit"] for x in profitable_npc_buys), 1),
        "total_daily_profit_insta": round(sum(max(0.0, x["daily_profit_insta"]) for x in profitable_npc_buys), 1),
    }

    bz_to_npc_result = evaluate_bz_to_npc(snapshot, budget=budget)
    craft_to_npc_result = evaluate_craft_to_npc(
        profile, recipes_doc, snapshot, budget=budget, exclude_forge=exclude_forge
    )

    return {
        "generated_at": snapshot["fetched_at"],
        "mode": "bazaar_and_fast_npc_only",
        "budget_mode": budget_mode,
        "budget_coins": round(budget, 2),
        "bazaar_tax_rate": bz_tax_rate,
        "summary": {
            "total_catalog_recipes": sum(
                1
                for r in all_recipes
                if not (exclude_forge and r.get("recipe_type") == "forge")
                and (r.get("output_id") or r["id"]) in bazaar
            ),
            "unlocked_recipes": len(results),
            "locked_hidden": locked_hidden_count,
            "unpriced_skipped": unpriced_skipped_count,
            "unlocked_affordable_safe_profitable": sum(
                1 for r in results if r["affordable"] and r["is_safe"] and r["buy_order_profit"] > 0
            ),
            "flagged_count": sum(1 for r in results if not r["is_safe"]),
        },
        "flips": results,
        "craft_to_npc": craft_to_npc_result["items"],
        "craft_to_npc_summary": craft_to_npc_result["summary"],
        "bz_to_npc": bz_to_npc_result["items"],
        "bz_to_npc_summary": bz_to_npc_result["summary"],
        "npc_arbitrage": npc_arb_list,
        "npc_to_bz_summary": npc_to_bz_summary,
    }


class FlipperEngine:
    """High-level orchestrator used by both CLI and the web dashboard server."""

    def __init__(self, workspace_dir: str | Path | None = None) -> None:
        self.base_dir = Path(workspace_dir) if workspace_dir else Path(__file__).parent
        self.profile_path = self.base_dir / "profile_config.json"
        self.recipes_path = self.base_dir / "recipes.json"
        self.market_client = MarketDataClient(cache_ttl_seconds=30)

    def load_profile(self) -> dict[str, Any]:
        if not self.profile_path.exists():
            raise FileNotFoundError(f"Missing {self.profile_path}")
        return json.loads(self.profile_path.read_text(encoding="utf-8"))

    def load_recipes(self) -> dict[str, Any]:
        if not self.recipes_path.exists():
            raise FileNotFoundError(f"Missing {self.recipes_path}")
        return json.loads(self.recipes_path.read_text(encoding="utf-8"))

    def refresh_profile(self, identifier: str | None = None) -> dict[str, Any]:
        from profile_fetcher import fetch_and_save_profile

        target = identifier
        if not target and self.profile_path.exists():
            existing = self.load_profile()
            target = existing.get("uuid") or existing.get("username")
        if not target:
            raise ValueError("No username or UUID provided to refresh profile.")
        return fetch_and_save_profile(target, self.profile_path)

    def compute_dashboard_payload(
        self,
        force_market_refresh: bool = False,
        budget_mode: str = "liquid",
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        active_profile = profile or self.load_profile()
        recipes_doc = self.load_recipes()
        snapshot = self.market_client.get_snapshot(force_refresh=force_market_refresh)
        analysis = evaluate_flips(active_profile, recipes_doc, snapshot, budget_mode=budget_mode)
        return {
            "profile": active_profile,
            "analysis": analysis,
        }


if __name__ == "__main__":
    engine = FlipperEngine()
    payload = engine.compute_dashboard_payload(force_market_refresh=True)
    analysis = payload["analysis"]
    print(f"Summary: {json.dumps(analysis['summary'])}")
    print("\nTop 15 Unlocked, Affordable, Safe Bazaar-to-Bazaar Flips:")
    top = [
        f
        for f in analysis["flips"]
        if f["affordable"] and f["is_safe"] and f["buy_order_profit"] > 0
    ][:15]
    for item in top:
        print(
            f"  - {item['name']:30s} [{item['category']:21s}] "
            f"Cost={item['buy_order_cost']:>10,.0f}c | Sell={item['sell_price']:>10,.0f}c | "
            f"Tax={item['taxes_and_fees']:>7,.0f}c | Profit={item['buy_order_profit']:>+9,.0f}c "
            f"({item['buy_order_roi']:+.1f}%) | FastCraft={item['insta_buy_profit']:>+9,.0f}c | {item['volume_label']}"
        )
