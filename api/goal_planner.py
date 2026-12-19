"""Goal-Setting & Profit Roadmap Optimizer for Hypixel SkyBlock Craft Flipper.

Supports:
  - Coin targets (e.g. '100M', '1.5B', '25000000')
  - Target SkyBlock items (e.g. 'Hyperion', 'Giant\'s Sword', 'Terminator')
    resolved via item_catalog.json and live Hypixel Bazaar / Coflnet BIN prices.
  - Dynamic compounding craft-flip roadmap using unlocked Bazaar-to-Bazaar recipes
    bounded by current funds and Bazaar 7-day moving volume liquidity limits.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import requests

COFL_ITEM_BIN_URL = "https://sky.coflnet.com/api/item/price/{tag}/bin"
COFL_NEU_BIN_URL = "https://sky.coflnet.com/api/prices/neu"
USER_AGENT = "HypixelSkyblockCraftFlipper/2.0 (+http://localhost:8765)"

COIN_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([kmb]?)\s*$", re.IGNORECASE)
MULTIPLIERS = {"": 1.0, "k": 1_000.0, "m": 1_000_000.0, "b": 1_000_000_000.0}


def parse_coin_amount(raw: str | int | float) -> float:
    """Parse shorthand coin inputs like '100m', '1.5b', '500k', or '25,000,000'."""
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val <= 0:
            raise ValueError("Goal coin amount must be positive.")
        return val
    cleaned = str(raw).strip().replace(",", "").replace("_", "")
    m = COIN_RE.match(cleaned)
    if not m:
        raise ValueError(f"Invalid coin amount: '{raw}'. Try e.g. 100M, 50M, or 25000000.")
    val = float(m.group(1)) * MULTIPLIERS[m.group(2).lower()]
    if val <= 0:
        raise ValueError("Goal coin amount must be positive.")
    return val


def load_item_catalog(base_dir: Path | None = None) -> list[dict[str, str]]:
    path = (base_dir or Path(__file__).parent) / "item_catalog.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def search_goal_items(query: str, catalog: list[dict[str, str]], limit: int = 12) -> list[dict[str, str]]:
    """Rank SkyBlock items by exact, prefix, and substring match."""
    q = query.strip().lower()
    if not q:
        defaults = {"HYPERION", "GIANTS_SWORD", "TERMINATOR", "DIVAN_DRILL", "BOOSTER_COOKIE", "WARDEN_HELMET", "DARK_CLAYMORE", "SHADOW_FURY"}
        return [x for x in catalog if x["id"] in defaults][:limit]

    exact: list[dict[str, str]] = []
    prefix: list[dict[str, str]] = []
    substr: list[dict[str, str]] = []
    for item in catalog:
        name_l = item["name"].lower()
        id_l = item["id"].lower()
        if name_l == q or id_l == q:
            exact.append(item)
        elif name_l.startswith(q) or id_l.startswith(q):
            prefix.append(item)
        elif q in name_l or q in id_l:
            substr.append(item)

    return (exact + prefix + substr)[:limit]


def _fetch_target_item_price(item_id: str, bazaar_products: dict[str, Any]) -> dict[str, Any]:
    """Resolve live buy price for a goal item from Hypixel Bazaar or Coflnet Lowest BIN."""
    if item_id in bazaar_products:
        prod = bazaar_products[item_id]
        buy_summary = prod.get("buy_summary") or []
        qs = prod.get("quick_status") or {}
        price = float(buy_summary[0]["pricePerUnit"]) if buy_summary else float(qs.get("buyPrice") or 0.0)
        if price > 0:
            return {
                "price": round(price, 1),
                "second_lowest": None,
                "source": "Hypixel Bazaar (Insta-Buy)",
            }

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    try:
        resp = requests.get(COFL_ITEM_BIN_URL.format(tag=item_id), headers=headers, timeout=8)
        if resp.status_code == 200:
            data = resp.json()
            lowest = float(data.get("lowest") or 0.0)
            second = float(data.get("secondLowest") or 0.0)
            if lowest > 0:
                return {
                    "price": lowest,
                    "second_lowest": second if second > 0 else None,
                    "source": "Coflnet Live Lowest BIN",
                }
    except Exception:  # noqa: BLE001
        pass

    try:
        resp = requests.get(COFL_NEU_BIN_URL, headers=headers, timeout=10)
        if resp.status_code == 200:
            neu = resp.json()
            val = float(neu.get(item_id) or 0.0)
            if val > 0:
                return {
                    "price": val,
                    "second_lowest": None,
                    "source": "Coflnet NEU Reference BIN",
                }
    except Exception:  # noqa: BLE001
        pass

    raise ValueError(f"Could not find an active Bazaar or Auction House BIN price for '{item_id}'.")


def resolve_goal_target(
    goal_type: str,
    goal_value: str,
    bazaar_products: dict[str, Any],
    catalog: list[dict[str, str]],
) -> dict[str, Any]:
    """Resolve either a coin goal or a named SkyBlock item goal into a numeric target."""
    if goal_type == "coins":
        target_coins = parse_coin_amount(goal_value)
        return {
            "goal_type": "coins",
            "item_id": None,
            "goal_name": f"{target_coins:,.0f} Coins",
            "target_coins": round(target_coins, 2),
            "price_source": "Custom Coin Target",
            "second_lowest_bin": None,
        }

    if goal_type == "item":
        matches = search_goal_items(goal_value, catalog, limit=5)
        if not matches:
            candidate_id = goal_value.strip().upper().replace(" ", "_").replace("'", "")
            candidate_name = goal_value.strip()
        else:
            candidate_id = matches[0]["id"]
            candidate_name = matches[0]["name"]

        price_info = _fetch_target_item_price(candidate_id, bazaar_products)
        return {
            "goal_type": "item",
            "item_id": candidate_id,
            "goal_name": candidate_name,
            "target_coins": float(price_info["price"]),
            "price_source": price_info["source"],
            "second_lowest_bin": price_info["second_lowest"],
        }

    raise ValueError(f"Unsupported goal_type '{goal_type}'. Use 'coins' or 'item'.")


def _daily_liquidity_craft_cap(
    flip: dict[str, Any],
    bazaar_products: dict[str, Any],
    liquidity_fraction: float,
) -> tuple[int, float]:
    """Compute max crafts per day bounded by 7-day moving volume across output and inputs."""
    out_id = flip.get("output_id") or flip["id"]
    out_prod = bazaar_products.get(out_id) or {}
    out_qs = out_prod.get("quick_status") or {}
    out_weekly = min(int(out_qs.get("buyMovingWeek") or 0), int(out_qs.get("sellMovingWeek") or 0))
    out_daily = out_weekly / 7.0
    if out_weekly < 500 or out_daily <= 0:
        return 0, 0.0

    out_qty = max(1, int(flip.get("output_qty") or 1))
    cap_crafts = int((out_daily * liquidity_fraction) // out_qty)

    for ing in flip.get("ingredients") or []:
        iprod = bazaar_products.get(ing["item_id"]) or {}
        iqs = iprod.get("quick_status") or {}
        iweekly = min(int(iqs.get("buyMovingWeek") or 0), int(iqs.get("sellMovingWeek") or 0))
        idaily = iweekly / 7.0
        if iweekly < 500 or idaily <= 0:
            return 0, out_daily
        ing_cap = int((idaily * liquidity_fraction) // max(1, int(ing["qty"])))
        cap_crafts = min(cap_crafts, ing_cap)

    return max(0, cap_crafts), out_daily


def build_profit_roadmap(
    profile: dict[str, Any],
    analysis: dict[str, Any],
    bazaar_products: dict[str, Any],
    goal: dict[str, Any],
    capital_mode: str = "liquid",
    fast_craft: bool = False,
    include_forge: bool = False,
    liquidity_fraction: float = 0.15,
    max_steps: int = 40,
    max_days: int = 14,
    alternatives_per_step: int = 3,
    step_overrides: dict[int, str] | None = None,
    include_npc_steps: bool = True,
) -> dict[str, Any]:
    """Simulate a compounding roadmap across BZ->BZ crafts, BZ->NPC, and NPC->BZ flips."""
    economy = profile.get("economy") or {}
    purse = float(economy.get("purse") or 0.0)
    bank = float(economy.get("bank_balance") or 0.0)
    personal_bank = float(economy.get("personal_bank") or 0.0)
    total_liquid = float(economy.get("total_liquid_coins") or (purse + bank + personal_bank))

    starting_capital = purse if capital_mode == "purse" else total_liquid
    target_coins = float(goal["target_coins"])
    coin_gap = max(0.0, target_coins - starting_capital)
    progress_pct = min(100.0, (starting_capital / target_coins) * 100.0) if target_coins > 0 else 100.0

    cost_key = "insta_buy_cost" if fast_craft else "buy_order_cost"
    profit_key = "insta_buy_profit" if fast_craft else "buy_order_profit"
    roi_key = "insta_buy_roi" if fast_craft else "buy_order_roi"

    mining = profile.get("mining") or {}
    hotm_lvl = int(mining.get("hotm_level") or 0)
    total_forge_slots = int(mining.get("total_forge_slots") or (min(7, hotm_lvl + 1) if hotm_lvl >= 2 else 0))
    active_forge_slots = int(mining.get("active_forge_slots") or 0)
    quick_forge_lvl = int(mining.get("quick_forge_level") or 0)
    quick_forge_red = float(mining.get("quick_forge_reduction") or round(min(20, max(0, quick_forge_lvl)) * 0.015, 4))

    # Model parallel Forge slot clocks (currently occupied slots free up conservatively at 6.0h)
    occupied_init = min(active_forge_slots, total_forge_slots)
    free_init = max(0, total_forge_slots - occupied_init)
    forge_slot_clocks: list[float] = ([0.0] * free_init) + ([6.0] * occupied_init)

    # Build unified candidate pool: BZ->BZ Craft Flips + BZ->NPC Flips + NPC->BZ Daily Flips
    candidates: list[dict[str, Any]] = []
    daily_caps: dict[str, int] = {}
    out_daily_vols: dict[str, float] = {}

    for flip in analysis.get("flips") or []:
        if not flip.get("unlocked") or not flip.get("is_safe"):
            continue
        if not include_forge and flip.get("recipe_type") == "forge":
            continue
        unit_cost = float(flip.get(cost_key) or 0.0)
        unit_profit = float(flip.get(profit_key) or 0.0)
        if unit_cost <= 0 or unit_profit <= 0:
            continue

        cap, out_daily = _daily_liquidity_craft_cap(flip, bazaar_products, liquidity_fraction)
        if cap < 1:
            continue

        cand = dict(flip)
        cand["step_kind"] = "craft"
        cand["target_item_id"] = flip["id"]
        cand["_unit_cost"] = unit_cost
        cand["_unit_profit"] = unit_profit
        cand["_unit_roi"] = float(flip.get(roi_key) or 0.0)
        cand["_unit_tax"] = float(flip.get("taxes_and_fees") or 0.0)
        cand["_max_batch"] = 2500
        candidates.append(cand)
        daily_caps[cand["id"]] = cap
        out_daily_vols[cand["id"]] = out_daily

    if include_npc_steps:
        # 2) BZ -> Craft -> NPC Zero-Tax Flips (unlocked crafts, 15% input BZ vol, 200M/day NPC cap)
        for cn in analysis.get("craft_to_npc") or []:
            if not cn.get("unlocked") or not cn.get("is_safe"):
                continue
            if fast_craft:
                if not cn.get("instant_profitable"):
                    continue
                unit_cost = float(cn.get("insta_buy_cost") or 0.0)
                unit_profit = float(cn.get("insta_buy_profit") or 0.0)
                unit_roi = float(cn.get("insta_buy_roi") or 0.0)
            else:
                if cn.get("order_profitable"):
                    unit_cost = float(cn.get("buy_order_cost") or 0.0)
                    unit_profit = float(cn.get("buy_order_profit") or 0.0)
                    unit_roi = float(cn.get("buy_order_roi") or 0.0)
                elif cn.get("instant_profitable"):
                    unit_cost = float(cn.get("insta_buy_cost") or 0.0)
                    unit_profit = float(cn.get("insta_buy_profit") or 0.0)
                    unit_roi = float(cn.get("insta_buy_roi") or 0.0)
                else:
                    continue

            cap = int(cn.get("safe_daily_crafts") or 0)
            if unit_cost <= 0 or unit_profit <= 0 or cap < 1:
                continue

            cid = f"CRAFT2NPC:{cn['id']}"
            cand = dict(cn)
            cand["id"] = cid
            cand["target_item_id"] = cn["id"]
            cand["step_kind"] = "craft_to_npc"
            cand["raw_name"] = cn["name"]
            cand["name"] = f"{cn['name']} (Craft → NPC)"
            cand["category"] = f"{cn['category']} • NPC Sell"
            cand["_unit_cost"] = unit_cost
            cand["_unit_profit"] = unit_profit
            cand["_unit_roi"] = unit_roi
            cand["_unit_tax"] = 0.0
            cand["_max_batch"] = 2500
            candidates.append(cand)
            daily_caps[cid] = cap
            out_daily_vols[cid] = max(1.0, float(cn.get("daily_volume") or 1))

        # 3) BZ -> NPC Zero-Tax Flips (bounded by Bazaar 7-day volume AND 200M/day NPC sell cap)
        for bn in analysis.get("bz_to_npc") or []:
            iid = bn["item_id"]
            if fast_craft:
                if not bn.get("instant_profitable"):
                    continue
                unit_cost = float(bn.get("bz_insta_buy_price") or 0.0)
                unit_profit = float(bn.get("insta_buy_profit_each") or 0.0)
                unit_roi = float(bn.get("insta_roi_pct") or 0.0)
            else:
                if bn.get("order_profitable"):
                    unit_cost = float(bn.get("bz_buy_order_price") or 0.0)
                    unit_profit = float(bn.get("buy_order_profit_each") or 0.0)
                    unit_roi = float(bn.get("order_roi_pct") or 0.0)
                elif bn.get("instant_profitable"):
                    unit_cost = float(bn.get("bz_insta_buy_price") or 0.0)
                    unit_profit = float(bn.get("insta_buy_profit_each") or 0.0)
                    unit_roi = float(bn.get("insta_roi_pct") or 0.0)
                else:
                    continue

            if unit_cost <= 0 or unit_profit <= 0:
                continue

            weekly_tight = min(int(bn.get("buy_moving_week") or 0), int(bn.get("sell_moving_week") or 0))
            if weekly_tight < 500:
                continue
            daily_tight = weekly_tight / 7.0
            liq_cap = int(daily_tight * liquidity_fraction)
            if fast_craft and int(bn.get("insta_buy_available") or 0) > 0:
                liq_cap = min(liq_cap, int(bn["insta_buy_available"]))
            if liq_cap < 1:
                continue

            cid = f"BZ2NPC:{iid}"
            npc_sell = float(bn["npc_sell_price"])
            candidates.append({
                "id": cid,
                "target_item_id": iid,
                "step_kind": "bz_to_npc",
                "name": f"{bn['name']} (BZ → NPC)",
                "raw_name": bn["name"],
                "category": "BZ → NPC Floor",
                "recipe_type": "bz_to_npc",
                "output_qty": 1,
                "daily_volume": int(bn.get("daily_volume") or 0),
                "npc_sell_price": npc_sell,
                "stackable": bool(bn.get("stackable", True)),
                "max_stack_size": int(bn.get("max_stack_size") or 64),
                "_unit_cost": unit_cost,
                "_unit_profit": unit_profit,
                "_unit_roi": unit_roi,
                "_unit_tax": 0.0,
                "_max_batch": 100_000,
            })
            daily_caps[cid] = liq_cap
            out_daily_vols[cid] = daily_tight

        # 3) NPC -> BZ Daily Buyouts (640/day Hub NPC cap)
        bz_tax_rate = float(analysis.get("bazaar_tax_rate") or 0.0125)
        for nb in analysis.get("npc_arbitrage") or []:
            unit_profit = float(nb["daily_profit_insta"] if fast_craft else nb["daily_profit"]) / max(1, int(nb.get("daily_cap") or 640))
            if unit_profit <= 0:
                continue
            unit_cost = float(nb.get("npc_price") or 0.0)
            if unit_cost <= 0:
                continue
            cap = int(nb.get("daily_cap") or 640)
            iid = nb["item_id"]
            cid = f"NPC2BZ:{iid}"
            sell_ref = float(nb.get("bz_insta_sell") if fast_craft else nb.get("bz_sell_offer"))
            candidates.append({
                "id": cid,
                "target_item_id": iid,
                "step_kind": "npc_to_bz",
                "name": f"{nb['name']} (NPC → BZ)",
                "raw_name": nb["name"],
                "merchant": nb["merchant"],
                "category": "NPC → BZ Daily",
                "recipe_type": "npc_to_bz",
                "output_qty": 1,
                "daily_volume": cap,
                "_unit_cost": unit_cost,
                "_unit_profit": unit_profit,
                "_unit_roi": (unit_profit / unit_cost) * 100.0,
                "_unit_tax": sell_ref * bz_tax_rate,
                "_max_batch": cap,
            })
            daily_caps[cid] = cap
            out_daily_vols[cid] = float(cap)

    warning: str | None = None
    if coin_gap <= 0:
        return {
            "goal": goal,
            "capital_mode": capital_mode,
            "starting_capital": round(starting_capital, 2),
            "purse": round(purse, 2),
            "bank_balance": round(bank, 2),
            "total_liquid": round(total_liquid, 2),
            "coin_gap": 0.0,
            "progress_pct": 100.0,
            "goal_reached": True,
            "projected_final_coins": round(starting_capital, 2),
            "estimated_cycles": 0,
            "estimated_days": 0,
            "total_profit_planned": 0.0,
            "total_volume_moved": 0.0,
            "fast_craft": fast_craft,
            "include_forge": include_forge,
            "liquidity_fraction": liquidity_fraction,
            "warning": None,
            "steps": [],
        }

    if not candidates:
        warning = "No unlocked, high-liquidity Bazaar craft flips are currently profitable under these settings."
    elif starting_capital < min(float(c["_unit_cost"]) for c in candidates):
        cheapest = min(candidates, key=lambda c: float(c["_unit_cost"]))
        if capital_mode == "purse" and total_liquid >= float(cheapest["_unit_cost"]):
            warning = (
                f"Your Purse only has {purse:,.0f}c (Bank has {bank:,.0f}c). "
                f"Withdraw coins from your Bank or switch Capital Source to 'Purse + Bank (Liquid)' "
                f"(cheapest flip: {cheapest['name']} at {cheapest['_unit_cost']:,.0f}c)."
            )
        else:
            warning = (
                f"Current capital ({starting_capital:,.0f}c) is below the cheapest profitable craft "
                f"({cheapest['name']} at {cheapest['_unit_cost']:,.0f}c)."
            )

    steps: list[dict[str, Any]] = []
    capital = starting_capital
    current_day = 1
    remaining_caps = dict(daily_caps)
    remaining_npc_sell_coins = 200_000_000.0
    total_profit_planned = 0.0
    total_volume_moved = 0.0

    def _simulate_forge_schedule(
        flip: dict[str, Any], batch_qty: int, clocks: list[float], mutate: bool
    ) -> dict[str, Any] | None:
        if flip.get("recipe_type") != "forge" or not clocks:
            return None
        work_clocks = clocks if mutate else list(clocks)
        eff_hr = max(0.01, float(flip.get("effective_forge_hours") or flip.get("forge_hours") or 1.0))
        base_hr = float(flip.get("forge_hours") or eff_hr)
        starts: list[float] = []
        finishes: list[float] = []
        used_slots: set[int] = set()
        for _ in range(batch_qty):
            slot_idx = min(range(len(work_clocks)), key=lambda i: work_clocks[i])
            st_hr = work_clocks[slot_idx]
            fn_hr = st_hr + eff_hr
            work_clocks[slot_idx] = fn_hr
            starts.append(st_hr)
            finishes.append(fn_hr)
            used_slots.add(slot_idx)
        min_st = round(min(starts), 1)
        max_fn = round(max(finishes), 1)
        return {
            "base_hours_each": round(base_hr, 2),
            "effective_hours_each": round(eff_hr, 2),
            "quick_forge_reduction_pct": round(quick_forge_red * 100.0, 1),
            "slots_used": len(used_slots),
            "total_slots": total_forge_slots,
            "start_hour": min_st,
            "finish_hour": max_fn,
            "wall_hours": round(max_fn - min_st, 1),
        }

    def _build_option_payload(
        flip: dict[str, Any],
        batch_qty: int,
        cap_before: float,
        day_num: int,
        mutate_forge: bool,
    ) -> dict[str, Any]:
        fid = flip["id"]
        skind = flip.get("step_kind", "craft")
        unit_cost = float(flip["_unit_cost"])
        unit_profit = float(flip["_unit_profit"])
        unit_tax = float(flip["_unit_tax"])
        out_qty_each = max(1, int(flip.get("output_qty") or 1))
        out_qty_total = batch_qty * out_qty_each
        cycle_cost = batch_qty * unit_cost
        cycle_tax = batch_qty * unit_tax
        cycle_profit = batch_qty * unit_profit
        cap_after = cap_before + cycle_profit

        out_daily = out_daily_vols.get(fid) or 1.0
        liquidity_share_pct = min(100.0, (out_qty_total / out_daily) * 100.0)

        if skind == "bz_to_npc":
            scaled_materials = [{
                "item_id": flip["target_item_id"],
                "name": f"{flip['raw_name']} (Buy on BZ → Sell to NPC @ {flip['npc_sell_price']:,.1f}c)",
                "qty": batch_qty,
                "cost": round(cycle_cost, 1),
            }]
        elif skind == "npc_to_bz":
            scaled_materials = [{
                "item_id": flip["target_item_id"],
                "name": f"{flip['raw_name']} (Buy from {flip['merchant']} → Sell on BZ)",
                "qty": batch_qty,
                "cost": round(cycle_cost, 1),
            }]
        else:
            unit_ing_cost_key = "insta_buy_total" if fast_craft else "buy_order_total"
            scaled_materials = [
                {
                    "item_id": ing["item_id"],
                    "name": ing["name"],
                    "qty": int(ing["qty"]) * batch_qty,
                    "cost": round(float(ing[unit_ing_cost_key]) * batch_qty, 1),
                }
                for ing in flip.get("ingredients") or []
            ]

        return {
            "day": day_num,
            "item_id": fid,
            "target_item_id": flip.get("target_item_id", fid),
            "step_kind": skind,
            "name": flip["name"],
            "raw_name": flip.get("raw_name", flip["name"]),
            "merchant": flip.get("merchant"),
            "npc_sell_price": flip.get("npc_sell_price"),
            "stackable": flip.get("stackable"),
            "max_stack_size": flip.get("max_stack_size"),
            "category": flip["category"],
            "recipe_type": flip.get("recipe_type", "crafting"),
            "forge_hours": flip.get("forge_hours"),
            "effective_forge_hours": flip.get("effective_forge_hours"),
            "forge_schedule": _simulate_forge_schedule(flip, batch_qty, forge_slot_clocks, mutate=mutate_forge),
            "batch_qty": batch_qty,
            "output_qty_total": out_qty_total,
            "cost_per_craft": round(unit_cost, 2),
            "profit_per_craft": round(unit_profit, 2),
            "roi_pct": round(float(flip.get("_unit_roi") or 0.0), 2),
            "cycle_cost": round(cycle_cost, 1),
            "cycle_tax": round(cycle_tax, 1),
            "cycle_profit": round(cycle_profit, 1),
            "capital_before": round(cap_before, 1),
            "capital_after": round(cap_after, 1),
            "daily_volume": int(flip.get("daily_volume") or 0),
            "liquidity_share_pct": round(liquidity_share_pct, 1),
            "materials": scaled_materials,
        }

    while capital < target_coins and len(steps) < max_steps and current_day <= max_days and not warning:
        scored: list[tuple[float, float, dict[str, Any], int]] = []
        needed_coins = target_coins - capital
        day_end_hour = current_day * 24.0

        for flip in candidates:
            fid = flip["id"]
            rem_cap = remaining_caps.get(fid, 0)
            if rem_cap < 1:
                continue
            unit_cost = float(flip["_unit_cost"])
            if unit_cost > capital:
                continue
            unit_profit = float(flip["_unit_profit"])

            npc_sell_cap_qty = 100_000
            if flip.get("step_kind") in ("bz_to_npc", "craft_to_npc"):
                npc_p = float(flip["npc_sell_price"])
                npc_sell_cap_qty = int(remaining_npc_sell_coins // npc_p) if npc_p > 0 else 0
                if npc_sell_cap_qty < 1:
                    continue

            is_forge = flip.get("recipe_type") == "forge"
            forge_cap_today = 100_000
            if is_forge:
                if not forge_slot_clocks:
                    continue
                eff_hr = float(flip.get("effective_forge_hours") or flip.get("forge_hours") or 1.0)
                forge_cap_today = sum(
                    max(0, int((day_end_hour - clk) // max(0.01, eff_hr)))
                    for clk in forge_slot_clocks
                )
                if forge_cap_today < 1:
                    continue

            affordable_batch = int(capital // unit_cost)
            needed_batch = max(1, math.ceil(needed_coins / unit_profit))
            batch_qty = min(
                affordable_batch,
                rem_cap,
                needed_batch,
                npc_sell_cap_qty,
                forge_cap_today,
                int(flip.get("_max_batch") or 2500),
            )
            if batch_qty < 1:
                continue

            cycle_profit = batch_qty * unit_profit
            score_tie = float(flip.get("_unit_roi") or 0.0)
            scored.append((cycle_profit, score_tie, flip, batch_qty))

        if not scored:
            # Advance to next day if any flip is affordable or Forge items need >24h to finish
            any_affordable = any(float(f["_unit_cost"]) <= capital for f in candidates)
            if any_affordable and current_day < max_days:
                current_day += 1
                remaining_caps = dict(daily_caps)
                remaining_npc_sell_coins = 200_000_000.0
                continue
            break

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        step_num = len(steps) + 1
        chosen_idx = 0
        if step_overrides and step_num in step_overrides:
            wanted_id = step_overrides[step_num]
            for idx, entry in enumerate(scored):
                if entry[2]["id"] == wanted_id:
                    chosen_idx = idx
                    break

        _, _, chosen_flip, chosen_qty = scored[chosen_idx]

        # Build alternatives from non-chosen top candidates BEFORE mutating forge_slot_clocks
        alts: list[dict[str, Any]] = []
        if alternatives_per_step > 0:
            for idx, (_, _, alt_flip, alt_qty) in enumerate(scored):
                if idx == chosen_idx:
                    continue
                alts.append(
                    _build_option_payload(
                        alt_flip, alt_qty, capital, current_day, mutate_forge=False
                    )
                )
                if len(alts) >= alternatives_per_step:
                    break

        step_payload = _build_option_payload(
            chosen_flip, chosen_qty, capital, current_day, mutate_forge=True
        )
        step_payload["step"] = step_num
        step_payload["overridden"] = chosen_idx != 0
        step_payload["alternatives"] = alts
        steps.append(step_payload)

        fid = chosen_flip["id"]
        capital = step_payload["capital_after"]
        remaining_caps[fid] = max(0, remaining_caps[fid] - chosen_qty)
        if chosen_flip.get("step_kind") in ("bz_to_npc", "craft_to_npc"):
            remaining_npc_sell_coins = max(
                0.0,
                remaining_npc_sell_coins - (chosen_qty * float(chosen_flip["npc_sell_price"])),
            )
        total_profit_planned += step_payload["cycle_profit"]
        total_volume_moved += step_payload["cycle_cost"]

    if not warning and capital < target_coins and len(steps) > 0:
        warning = (
            f"Showing first {len(steps)} cycles across {current_day} day(s) of safe Bazaar liquidity "
            f"(reaching {capital:,.0f}c of {target_coins:,.0f}c). Repeat top cycles as orders fill."
        )

    from fast_methods import match_fast_methods

    fast_kb = match_fast_methods(profile, analysis)
    matched_active = [
        m for m in fast_kb["methods"] if m["unlocked"] and m["category"] != "Market"
    ][:6]

    bz_to_npc_top = (analysis.get("bz_to_npc") or [])[:5]
    craft_to_npc_top = (analysis.get("craft_to_npc") or [])[:5]
    npc_to_bz_top = [x for x in (analysis.get("npc_arbitrage") or []) if x.get("profitable")][:6]

    return {
        "goal": goal,
        "capital_mode": capital_mode,
        "starting_capital": round(starting_capital, 2),
        "purse": round(purse, 2),
        "bank_balance": round(bank, 2),
        "total_liquid": round(total_liquid, 2),
        "coin_gap": round(coin_gap, 2),
        "progress_pct": round(progress_pct, 2),
        "goal_reached": capital >= target_coins,
        "projected_final_coins": round(capital, 2),
        "estimated_cycles": len(steps),
        "estimated_days": current_day if steps else 0,
        "total_profit_planned": round(total_profit_planned, 2),
        "total_volume_moved": round(total_volume_moved, 2),
        "fast_craft": fast_craft,
        "include_forge": False,
        "liquidity_fraction": liquidity_fraction,
        "warning": warning,
        "steps": steps,
        "recommendations": {
            "craft_to_npc_summary": analysis.get("craft_to_npc_summary") or {},
            "craft_to_npc_top": craft_to_npc_top,
            "bz_to_npc_summary": analysis.get("bz_to_npc_summary") or {},
            "bz_to_npc_top": bz_to_npc_top,
            "npc_to_bz_summary": analysis.get("npc_to_bz_summary") or {},
            "npc_to_bz_top": npc_to_bz_top,
            "matched_active_methods": matched_active,
            "excluded_methods": fast_kb["excluded_methods"],
        },
    }


def _fmt_coins(n: float) -> str:
    abs_n = abs(n)
    if abs_n >= 1e9:
        return f"{n / 1e9:.2f}B"
    if abs_n >= 1e6:
        return f"{n / 1e6:.2f}M"
    if abs_n >= 1e3:
        return f"{n / 1e3:.1f}k"
    return f"{n:.0f}"


def main() -> None:
    import argparse
    from flipper_engine import FlipperEngine

    parser = argparse.ArgumentParser(description="Hypixel SkyBlock Goal-Setting & Profit Roadmap CLI")
    goal_grp = parser.add_mutually_exclusive_group()
    goal_grp.add_argument("--goal", help="Target coin goal (e.g. 100M, 50m, 250000000)")
    goal_grp.add_argument("--goal-item", help="Target SkyBlock item name or ID (e.g. 'Hyperion', 'Giant\\'s Sword')")
    parser.add_argument("--capital", choices=("liquid", "purse"), default="liquid", help="Starting capital source")
    parser.add_argument("--fast-craft", action="store_true", help="Use Insta-Buy material costs")
    parser.add_argument("--methods", action="store_true", help="Show fast money methods, BZ->NPC flips, and NPC->BZ daily checklist")
    parser.add_argument("--refresh-purse", action="store_true", help="Re-fetch live purse & profile before planning")
    parser.add_argument("--alts", type=int, default=3, help="Number of alternative flips to show per step (default: 3)")
    parser.add_argument("--crafts-only", action="store_true", help="Exclude BZ->NPC and NPC->BZ steps from roadmap")
    args = parser.parse_args()

    engine = FlipperEngine()
    if args.refresh_purse:
        engine.refresh_profile()

    profile = engine.load_profile()
    recipes_doc = engine.load_recipes()
    snapshot = engine.market_client.get_snapshot(force_refresh=True)
    from flipper_engine import evaluate_flips
    from fast_methods import match_fast_methods

    analysis = evaluate_flips(profile, recipes_doc, snapshot, budget_mode=args.capital, exclude_forge=True)

    if args.methods:
        kb_res = match_fast_methods(profile, analysis)
        print(f"\n=== Fast Money Methods for {profile['username']} ({profile['active_profile']['profile_name']}) ===")
        print(f"Excluded: {', '.join(kb_res['excluded_methods'])}\n")
        print("--- Top Unlocked BZ -> Craft -> NPC Flips (Zero Tax, 200M/day Cap) ---")
        for cn in (analysis.get("craft_to_npc") or [])[:8]:
            stk = f"Stack x{cn['max_stack_size']}" if cn.get("stackable", True) else "Unstackable x1"
            print(
                f"  - {cn['name']:28s} [{stk:14s}] NPC={cn['npc_sell_price']:,.0f}c | "
                f"OrderCost={cn['buy_order_cost']:,.0f}c (Profit={cn['buy_order_profit']:+,.0f}c, SafeMax={_fmt_coins(cn['max_safe_profit'])}) | "
                f"InstaCost={cn['insta_buy_cost']:,.0f}c ({cn['insta_buy_profit']:+,.0f}c)"
            )
        print("\n--- Top Instant / Order BZ -> NPC Flips (Zero Tax, 200M/day Cap) ---")
        for b in analysis["bz_to_npc"][:8]:
            stk = f"Stack x{b['max_stack_size']}" if b.get("stackable", True) else "Unstackable x1"
            print(
                f"  - {b['name']:28s} [{stk:14s}] NPC={b['npc_sell_price']:,.0f}c | "
                f"InstaBuy={b['bz_insta_buy_price'] or 0:,.1f}c (Profit={b['insta_buy_profit_each'] or 0:+,.1f}c, Batch={_fmt_coins(b['total_batch_profit_insta'])}) | "
                f"Order={b['bz_buy_order_price'] or 0:,.1f}c (Profit={b['buy_order_profit_each'] or 0:+,.1f}c, Batch={_fmt_coins(b['total_batch_profit_order'])})"
            )
        ns = analysis["npc_to_bz_summary"]
        print(f"\n--- Daily NPC -> BZ Buyouts (640/day Cap, {ns['profitable_count']} profitable: +{_fmt_coins(ns['total_daily_profit_offer'])}c/day) ---")
        for n in [x for x in analysis["npc_arbitrage"] if x["profitable"]][:8]:
            print(f"  - {n['name']:18s} ({n['merchant']}): {n['npc_price']}c -> BZ {n['bz_sell_offer']}c | Daily Profit=+{_fmt_coins(n['daily_profit'])}")
        print("\n--- Matched Active Methods (fast_money_methods.md) ---")
        for m in kb_res["methods"]:
            tag = "UNLOCKED" if m["unlocked"] else f"LOCKED ({', '.join(m['missing_requirements'])})"
            print(f"  [{m['category']:16s}] {m['name']} ({m['speed']}) -> {tag} | {m['live_metric']}")
        return

    goal_type = "coins"
    goal_value = args.goal or "100M"
    if args.goal_item:
        goal_type = "item"
        goal_value = args.goal_item
    elif not args.goal:
        # Interactive prompt if neither flag is passed
        raw = input("Enter coin goal (e.g. 100M) or SkyBlock item (e.g. Hyperion) [100M]: ").strip()
        if raw:
            if COIN_RE.match(raw.replace(",", "")):
                goal_type, goal_value = "coins", raw
            else:
                goal_type, goal_value = "item", raw

    catalog = load_item_catalog(engine.base_dir)
    goal = resolve_goal_target(goal_type, goal_value, snapshot["bazaar"], catalog)
    roadmap = build_profit_roadmap(
        profile=profile,
        analysis=analysis,
        bazaar_products=snapshot["bazaar"],
        goal=goal,
        capital_mode=args.capital,
        fast_craft=args.fast_craft,
        include_forge=False,
        alternatives_per_step=max(0, args.alts),
        include_npc_steps=not args.crafts_only,
    )

    print(f"\n=== Goal: {goal['goal_name']} ({goal['target_coins']:,.0f}c via {goal['price_source']}) ===")
    print(
        f"Player: {profile['username']} ({profile['active_profile']['profile_name']}) | "
        f"Starting Capital ({args.capital}): {roadmap['starting_capital']:,.0f}c | "
        f"Remaining Gap: {roadmap['coin_gap']:,.0f}c ({roadmap['progress_pct']:.1f}% complete)"
    )
    if roadmap["warning"]:
        print(f"Note: {roadmap['warning']}")
    print(f"Estimated Cycles: {roadmap['estimated_cycles']} across {roadmap['estimated_days']} day(s)\n")
    for st in roadmap["steps"]:
        kind_tag = {
            "craft": "Craft",
            "craft_to_npc": "Craft→NPC",
            "bz_to_npc": "BZ→NPC",
            "npc_to_bz": "NPC→BZ",
        }.get(st.get("step_kind", "craft"), "Craft")
        print(
            f"Step {st['step']:2d} [Day {st['day']} • {kind_tag}]: {st['batch_qty']}x {st['name']} "
            f"(Cost: {_fmt_coins(st['cycle_cost'])}) -> Profit: +{_fmt_coins(st['cycle_profit'])} "
            f"({st['roi_pct']:.1f}% ROI, {st['liquidity_share_pct']}% of daily vol) -> "
            f"New Balance: {_fmt_coins(st['capital_after'])}"
        )
        for idx, alt in enumerate(st.get("alternatives") or [], start=1):
            print(
                f"    Alt {idx}: {alt['batch_qty']}x {alt['name']} "
                f"(Cost: {_fmt_coins(alt['cycle_cost'])}) -> +{_fmt_coins(alt['cycle_profit'])} "
                f"({alt['roi_pct']:.1f}% ROI, {alt['liquidity_share_pct']}% vol) -> {_fmt_coins(alt['capital_after'])}"
            )

    recs = roadmap.get("recommendations") or {}
    craft_npc = recs.get("craft_to_npc_top") or []
    bz_npc = recs.get("bz_to_npc_top") or []
    npc_bz_sum = recs.get("npc_to_bz_summary") or {}
    active = recs.get("matched_active_methods") or []
    print("\n--- Complementary Fast Money Options (Zero Forge/AH/Minions) ---")
    if craft_npc:
        top_cn = craft_npc[0]
        print(
            f"  * Craft -> NPC Top: {top_cn['name']} "
            f"(Order: {top_cn['buy_order_profit']:+,.0f}c/ea, SafeBatch: +{_fmt_coins(top_cn['max_safe_profit'])}c)"
        )
    if bz_npc:
        top_b = bz_npc[0]
        print(
            f"  * BZ -> NPC Floor: {top_b['name']} "
            f"(Insta: {top_b['insta_buy_profit_each'] or 0:+,.1f}c/ea, Order: {top_b['buy_order_profit_each'] or 0:+,.1f}c/ea)"
        )
    print(
        f"  * Daily NPC -> BZ (640/day): {npc_bz_sum.get('profitable_count', 0)} profitable items = "
        f"+{_fmt_coins(npc_bz_sum.get('total_daily_profit_offer', 0))}c/day"
    )
    for m in active[:4]:
        print(f"  * Active [{m['category']}]: {m['name']} ({m['speed']}) — {m['live_metric']}")


if __name__ == "__main__":
    main()
