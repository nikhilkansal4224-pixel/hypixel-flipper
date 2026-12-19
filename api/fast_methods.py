"""Knowledge base loader & profile matcher for fast_money_methods.md.

Ingests fast_money_methods.md and matches fast, active, and instant SkyBlock
money-making methods against the player's fetched profile_config.json stats
and live Bazaar / NPC market opportunities.

Strictly excludes Auction House flipping, Forge timers, passive Minions,
Kat pet upgrades, and long-term investments.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

EXCLUDED_CATEGORIES = [
    "Auction House Flipping",
    "Dwarven Forge Timers",
    "Passive Minions",
    "Kat Pet Upgrades",
    "Long-Term Investments",
]


def load_fast_methods_markdown(md_path: Path | None = None) -> dict[str, Any]:
    """Parse fast_money_methods.md into structured sections for the UI/CLI."""
    target = md_path or (Path(__file__).parent / "fast_money_methods.md")
    if not target.exists():
        return {"title": "Fast Money-Making Methods", "sections": [], "raw_markdown": ""}

    raw = target.read_text(encoding="utf-8")
    sections: list[dict[str, Any]] = []
    current_sec: dict[str, Any] | None = None
    current_sub: dict[str, Any] | None = None

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line == "---":
            continue
        if line.startswith("## "):
            current_sec = {"heading": line[3:].strip(), "subsections": [], "bullets": []}
            sections.append(current_sec)
            current_sub = None
        elif line.startswith("### ") and current_sec is not None:
            current_sub = {"subheading": line[4:].strip(), "bullets": []}
            current_sec["subsections"].append(current_sub)
        elif line.startswith("* "):
            clean = re.sub(r"\*\*(.+?)\*\*", r"\1", line[2:].strip())
            if current_sub is not None:
                current_sub["bullets"].append(clean)
            elif current_sec is not None:
                current_sec["bullets"].append(clean)

    return {
        "source_file": str(target.name),
        "excluded": EXCLUDED_CATEGORIES,
        "sections": sections,
        "raw_markdown": raw,
    }


def _fmt_coins(val: float) -> str:
    if abs(val) >= 1e6:
        return f"{val / 1e6:.2f}M"
    if abs(val) >= 1e3:
        return f"{val / 1e3:.1f}k"
    return f"{val:.0f}"


def match_fast_methods(
    profile: dict[str, Any],
    analysis: dict[str, Any] | None = None,
    md_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate all fast active money-making methods against live profile stats & market data."""
    kb = load_fast_methods_markdown(md_path)
    ap = profile.get("active_profile") or {}
    skills = profile.get("skills") or {}
    mining = profile.get("mining") or {}
    slayers = profile.get("slayers") or {}
    dungeons = profile.get("dungeons") or {}
    rift = profile.get("rift") or {}

    sb_lvl = int(ap.get("skyblock_level") or 0)
    farming_lvl = int(skills.get("farming") or 0)
    mining_lvl = int(skills.get("mining") or 0)
    combat_lvl = int(skills.get("combat") or 0)
    fishing_lvl = int(skills.get("fishing") or 0)
    foraging_lvl = int(skills.get("foraging") or 0)
    enchanting_lvl = int(skills.get("enchanting") or 0)
    hotm_lvl = int(mining.get("hotm_level") or 0)
    cata_lvl = int(dungeons.get("catacombs_level") or 0)
    rift_ok = bool(rift.get("unlocked", sb_lvl >= 12))

    # Extract live market highlights if analysis is available
    bz_to_npc_sum = (analysis or {}).get("bz_to_npc_summary") or {}
    craft_to_npc_sum = (analysis or {}).get("craft_to_npc_summary") or {}
    npc_to_bz_sum = (analysis or {}).get("npc_to_bz_summary") or {}
    flips = (analysis or {}).get("flips") or []
    top_craft = next((f for f in flips if f.get("affordable") and f.get("is_safe") and f.get("buy_order_profit", 0) > 0), None)

    methods: list[dict[str, Any]] = []

    def add_method(
        mid: str,
        name: str,
        category: str,
        speed: str,
        summary: str,
        requirements_text: str,
        unlocked: bool,
        missing: list[str],
        fit_score: int,
        live_metric: str,
    ) -> None:
        methods.append({
            "id": mid,
            "name": name,
            "category": category,
            "speed": speed,
            "summary": summary,
            "requirements_text": requirements_text,
            "unlocked": unlocked,
            "missing_requirements": missing,
            "fit_score": fit_score if unlocked else 0,
            "live_metric": live_metric,
        })

    # 1. Market & Flipping
    bz_ok = sb_lvl >= 7 or sb_lvl == 0
    bz_miss = [] if bz_ok else [f"SkyBlock Level 7 (yours: {sb_lvl})"]
    add_method(
        "bz_to_bz_craft",
        "Bazaar-to-Bazaar Craft Flipping",
        "Market",
        "Minutes",
        "Buy materials via Bazaar buy orders, craft unlocked recipes, and sell output on Bazaar.",
        "SkyBlock Lv 7 + Unlocked Collection/Slayer",
        bz_ok,
        bz_miss,
        98,
        (
            f"Top live: {top_craft['name']} (+{_fmt_coins(top_craft['buy_order_profit'])}c, {top_craft['buy_order_roi']:.0f}% ROI)"
            if top_craft
            else "Check Craft Flips tab"
        ),
    )

    top_inst_item = bz_to_npc_sum.get("top_instant_item")
    top_inst_prof = float(bz_to_npc_sum.get("top_instant_batch_profit") or 0.0)
    top_ord_item = bz_to_npc_sum.get("top_order_item")
    top_ord_prof = float(bz_to_npc_sum.get("top_order_batch_profit") or 0.0)
    add_method(
        "bz_to_npc",
        "Bazaar-to-NPC Flipping (Zero-Risk Floor)",
        "Market",
        "Instant",
        "Buy Bazaar items below npc_sell_price and liquidate tax-free at any Hub NPC (200M/day cap).",
        "SkyBlock Lv 7",
        bz_ok,
        bz_miss,
        96 if top_inst_prof > 0 else 86,
        (
            f"Instant floor: {top_inst_item} (+{_fmt_coins(top_inst_prof)}c batch) • Order top: {top_ord_item} (+{_fmt_coins(top_ord_prof)}c)"
            if top_inst_item
            else (f"Order top: {top_ord_item} (+{_fmt_coins(top_ord_prof)}c batch)" if top_ord_item else "No active spread > 0")
        ),
    )

    top_cn_item = craft_to_npc_sum.get("top_item")
    top_cn_prof = float(craft_to_npc_sum.get("top_max_safe_profit") or 0.0)
    top_cn_cnt = int(craft_to_npc_sum.get("total_profitable") or 0)
    add_method(
        "craft_to_npc",
        "Bazaar Craft-to-NPC Flipping (Zero Tax)",
        "Market",
        "Minutes",
        "Buy raw Bazaar ingredients, craft unlocked items, and sell crafted outputs tax-free to Hub NPCs (200M/day cap).",
        "SkyBlock Lv 7 + Unlocked Collection/Slayer",
        bz_ok,
        bz_miss,
        94 if top_cn_prof > 0 else 78,
        (
            f"{top_cn_cnt} profitable crafts • Top safe: {top_cn_item} (+{_fmt_coins(top_cn_prof)}c batch)"
            if top_cn_item
            else "No unlocked profitable Craft → NPC spread"
        ),
    )

    npc_daily_prof = float(npc_to_bz_sum.get("total_daily_profit_offer") or 0.0)
    npc_daily_cnt = int(npc_to_bz_sum.get("profitable_count") or 0)
    add_method(
        "npc_to_bz_daily",
        "NPC-to-Bazaar Daily Buyout (640/day)",
        "Daily",
        "2-5 Min / Day",
        "Buy out 640/day Hub shop items (Builder, Pat, Mine/Combat/Lumber Merchant) and sell on Bazaar.",
        "SkyBlock Lv 7",
        bz_ok,
        bz_miss,
        95 if npc_daily_prof > 0 else 70,
        f"{npc_daily_cnt} profitable NPC items today (+{_fmt_coins(npc_daily_prof)}c/day total)",
    )

    add_method(
        "bz_order_flip",
        "Bazaar-to-Bazaar Order Flipping",
        "Market",
        "Minutes",
        "Place Buy Orders +0.1c above top bid and flip immediately via Sell Offers -0.1c on high-volume items.",
        "SkyBlock Lv 7",
        bz_ok,
        bz_miss,
        85,
        f"Tax rate: {float((profile.get('upgrades') or {}).get('bazaar_tax_rate') or 0.0125) * 100:.3g}%",
    )

    # 2. Garden & Farming
    garden_ok = sb_lvl >= 5
    garden_miss = [] if garden_ok else [f"SkyBlock Level 5 (yours: {sb_lvl})"]
    add_method(
        "garden_farming",
        "Garden Crop, Pest & Visitor Farming",
        "Garden",
        "Active / Instant",
        "Farm straight-line Garden plots, clear Pests for rare books/items, and complete Garden Visitor trades.",
        "SkyBlock Lv 5 (Garden)",
        garden_ok,
        garden_miss,
        min(95, 65 + farming_lvl),
        f"Farming Lv {farming_lvl} • Instant Bazaar/NPC crop liquidation",
    )

    # 3. Mining
    add_method(
        "mining_resources",
        "Active Resource Mining (Coal / Flint / Mithril)",
        "Mining",
        "Active / Instant",
        "Mine Coal, Flint, Endstone, or Mithril and sell directly to Bazaar or NPC.",
        "None (Dwarven Mines recommended)",
        True,
        [],
        72 + min(20, mining_lvl // 2),
        f"Mining Lv {mining_lvl} • HotM {hotm_lvl}",
    )

    ch_ok = hotm_lvl >= 3
    add_method(
        "mining_gemstones",
        "Crystal Hollows Gemstone Mining (Ruby / Jade / Sapphire)",
        "Mining",
        "Active / Instant",
        "Mine gemstones with Mining Fortune & Pristine and sell Fine/Flawless gems to Bazaar or NPC.",
        "HotM 3+ (Crystal Hollows)",
        ch_ok,
        [] if ch_ok else [f"HotM 3 (yours: {hotm_lvl})"],
        80 + min(15, hotm_lvl * 2) if ch_ok else 0,
        f"HotM {hotm_lvl} • Mining Lv {mining_lvl} (Instant Bazaar/NPC cashout)",
    )

    glacite_ok = hotm_lvl >= 7
    add_method(
        "mining_glacite",
        "Glacite Tunnels & Mineshafts",
        "Mining",
        "Active / Instant",
        "Farm Glacite Mineshafts for fossils, corpses, and tungsten/umber.",
        "HotM 7",
        glacite_ok,
        [] if glacite_ok else [f"HotM 7 (yours: {hotm_lvl})"],
        90 if glacite_ok else 0,
        "Requires HotM 7" if not glacite_ok else f"HotM {hotm_lvl} unlocked",
    )

    # 4. Combat, Dungeons & Slayers
    end_ok = combat_lvl >= 12
    add_method(
        "combat_zealots",
        "Zealot & Bruiser Grinding (The End)",
        "Combat",
        "Active / Instant",
        "Kill Zealots / Zealot Bruisers for Summoning Eyes and sell directly on Bazaar.",
        "Combat 12+",
        end_ok,
        [] if end_ok else [f"Combat 12 (yours: {combat_lvl})"],
        78 if end_ok else 0,
        f"Combat Lv {combat_lvl} • Instant Summoning Eye Bazaar sales",
    )

    add_method(
        "combat_automaton",
        "Crystal Hollows Automaton Grinding",
        "Combat",
        "Active / Instant",
        "Farm Automatons in Precursor Remnants for the 6 robot parts and sell on Bazaar.",
        "HotM 3+ & Combat 12+",
        ch_ok and end_ok,
        ([] if ch_ok else [f"HotM 3 (yours: {hotm_lvl})"]) + ([] if end_ok else [f"Combat 12 (yours: {combat_lvl})"]),
        82 if (ch_ok and end_ok) else 0,
        "Precursor parts have high daily Bazaar liquidity",
    )

    frag_ok = cata_lvl >= 14
    add_method(
        "dungeons_frag_running",
        "Dungeons F7 Frag Running & Floor Clears",
        "Combat",
        "Active / Fast",
        "Rush F7 Blood Room solo for Giant fragments or run fast Catacombs chests for instant-sell drops.",
        "Catacombs 14+ (F7 optimal at 24+)",
        frag_ok,
        [] if frag_ok else [f"Catacombs 14 (yours: {cata_lvl})"],
        86 if cata_lvl >= 24 else (76 if frag_ok else 0),
        f"Catacombs Lv {cata_lvl}",
    )

    best_slayer = max((int((v or {}).get("level") or 0) for v in slayers.values()), default=0)
    add_method(
        "combat_slayers",
        "Active Slayer Boss Farming",
        "Combat",
        "Active",
        "Rapidly spawn & kill Revenant, Tarantula, Sven, Voidgloom, or Blaze bosses for Bazaar drops.",
        "Combat 10+",
        combat_lvl >= 10,
        [] if combat_lvl >= 10 else [f"Combat 10 (yours: {combat_lvl})"],
        74 + min(15, best_slayer * 2),
        f"Highest Slayer Lv {best_slayer} (Zombie {slayers.get('zombie', {}).get('level', 0)} / Spider {slayers.get('spider', {}).get('level', 0)} / Wolf {slayers.get('wolf', {}).get('level', 0)})",
    )

    ci_ok = combat_lvl >= 22
    add_method(
        "combat_kuudra",
        "Crimson Isle Kuudra Runs",
        "Combat",
        "Active / High",
        "Fast boss runs on the Crimson Isle for high-value end-game loot.",
        "Combat 22+ & Crimson Isle",
        ci_ok,
        [] if ci_ok else [f"Combat 22 (yours: {combat_lvl})"],
        80 if ci_ok else 0,
        f"Combat Lv {combat_lvl} ({'Crimson Isle accessible' if ci_ok else 'Locked'})",
    )

    # 5. The Rift Dimension
    add_method(
        "rift_grinds",
        "The Rift (Snakes, Berberis, Highlite, Gecko, Vampire)",
        "Rift",
        "Active / Zero Gear",
        "Zero main-profile gear required. Farm Rift Snakes, Berberis, Highlite, Geckos, or Vampire Slayer drops.",
        "SkyBlock Lv 12+ (or free Rift cooldown)",
        rift_ok,
        [] if rift_ok else [f"SkyBlock Level 12 (yours: {sb_lvl})"],
        88 if rift_ok else 0,
        f"Rift unlocked • {rift.get('motes_purse', 0):,} Motes • {rift.get('enigma_souls', 0)} Enigma Souls",
    )

    # 6. Fishing & Foraging/Hunting
    add_method(
        "fishing_foraging",
        "Active Fishing / Lava Fishing & Foraging/Hunting",
        "Fishing & Foraging",
        "Active",
        "Catch sea creatures (especially during Marina) or gather logs & attribute shards for instant Bazaar sales.",
        "None",
        True,
        [],
        68 + min(15, max(fishing_lvl, foraging_lvl) // 2),
        f"Fishing Lv {fishing_lvl} • Foraging Lv {foraging_lvl}",
    )

    # 7. Quick Daily Checks (< 5 min)
    ench_ok = enchanting_lvl >= 10
    add_method(
        "daily_experimentation",
        "Experimentation Table (Daily Superpairs)",
        "Daily",
        "< 5 Min / Day",
        "Complete daily Superpairs on your island for high-value Enchanted Books.",
        "Enchanting 10+",
        ench_ok,
        [] if ench_ok else [f"Enchanting 10 (yours: {enchanting_lvl})"],
        89 if ench_ok else 0,
        f"Enchanting Lv {enchanting_lvl} • Daily free XP + rare T6/T7 books",
    )

    add_method(
        "daily_matriarch",
        "Matriarch Heavy Pearls (Crimson Isle)",
        "Daily",
        "< 5 Min / Day",
        "Quick daily Belly of the Beast run for Heavy Pearls.",
        "Combat 22+ (Crimson Isle)",
        ci_ok,
        [] if ci_ok else [f"Combat 22 (yours: {combat_lvl})"],
        84 if ci_ok else 0,
        f"Combat Lv {combat_lvl}",
    )

    add_method(
        "daily_jacobs",
        "Jacob's Farming Contests",
        "Daily",
        "20 Min Event",
        "Join contests for your main crop to earn Jacob's Tickets, Medals, and Turbo books.",
        "SkyBlock Lv 5 (Garden)",
        garden_ok,
        garden_miss,
        79 if garden_ok else 0,
        f"Farming Lv {farming_lvl}",
    )

    methods.sort(key=lambda m: (m["unlocked"], m["fit_score"]), reverse=True)
    return {
        "knowledge_base": kb,
        "excluded_methods": EXCLUDED_CATEGORIES,
        "matched_count": sum(1 for m in methods if m["unlocked"]),
        "total_methods": len(methods),
        "methods": methods,
    }
