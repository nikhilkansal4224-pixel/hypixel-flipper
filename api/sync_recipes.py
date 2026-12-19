"""Build full Bazaar-to-Bazaar recipes.json from the NotEnoughUpdates (NEU) repository.

Fetches:
  1. NotEnoughUpdates-REPO master tarball (all SkyBlock items, crafting & Forge recipes)
  2. Hypixel Public Bazaar API (active Bazaar product IDs)
  3. Hypixel SkyBlock Collections API (official collection name -> ID mapping)

Filters strictly to recipes where BOTH the output item and ALL input ingredients
are actively traded on the Hypixel Bazaar, storing output_id, ingredients + quantities,
output_qty, forge_hours (if forge), and unlock requirements (collection, slayer, HotM).
"""

from __future__ import annotations

import argparse
import io
import json
import re
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

NEU_TARBALL_URL = "https://github.com/NotEnoughUpdates/NotEnoughUpdates-REPO/archive/refs/heads/master.tar.gz"
HYPIXEL_BAZAAR_URL = "https://api.hypixel.net/v2/skyblock/bazaar"
HYPIXEL_COLLECTIONS_URL = "https://api.hypixel.net/v2/resources/skyblock/collections"
HYPIXEL_ITEMS_URL = "https://api.hypixel.net/v2/resources/skyblock/items"

USER_AGENT = "HypixelSkyblockCraftFlipper/2.0 (+http://localhost:8765)"

ROMAN_MAP: dict[str, int] = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
    "XI": 11, "XII": 12, "XIII": 13, "XIV": 14, "XV": 15,
}

SLAYER_PREFIX_MAP: dict[str, str] = {
    "ZOMBIE": "zombie",
    "SPIDER": "spider",
    "WOLF": "wolf",
    "EMAN": "enderman",
    "ENDERMAN": "enderman",
    "BLAZE": "blaze",
    "VAMPIRE": "vampire",
}

COLOR_CODE_RE = re.compile(r"§.")

# Verified Hub NPC purchase prices for Bazaar-traded base materials (640 daily NPC cap).
NPC_PRICES: dict[str, dict[str, Any]] = {
    "COBBLESTONE": {"price": 1.0, "merchant": "Mine Merchant / Builder", "daily_cap": 640},
    "COAL": {"price": 2.0, "merchant": "Mine Merchant", "daily_cap": 640},
    "SAND": {"price": 2.0, "merchant": "Builder", "daily_cap": 640},
    "GRAVEL": {"price": 3.0, "merchant": "Builder / Pat", "daily_cap": 640},
    "FLINT": {"price": 4.0, "merchant": "Pat / Builder", "daily_cap": 640},
    "QUARTZ": {"price": 4.0, "merchant": "Builder", "daily_cap": 640},
    "PACKED_ICE": {"price": 9.0, "merchant": "Builder", "daily_cap": 640},
    "ICE": {"price": 1.0, "merchant": "Builder", "daily_cap": 640},
}


# Hidden craft/progression requirements omitted in NEU's crafttext field.
HIDDEN_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "BOX_OF_FISHING_BAIT_COMMON": {"bestiary_any": ["sea_walker"], "skill": {"fishing": 2}},
    "BOX_OF_FISHING_BAIT_UNCOMMON": {"bestiary_any": ["sea_archer"], "skill": {"fishing": 7}},
    "BOX_OF_FISHING_BAIT_RARE": {"bestiary_any": ["sea_leech"], "skill": {"fishing": 16}},
    "BOX_OF_FISHING_BAIT_EPIC": {"bestiary_any": ["outpost_protector", "deep_sea_protector"], "skill": {"fishing": 18}},
    "BOX_OF_FISHING_BAIT_LEGENDARY": {"bestiary_any": ["hub_guardian", "guardian_defender"], "skill": {"fishing": 17}},
    "BOX_OF_FISHING_BAIT_MYTHIC": {"bestiary_any": ["water_hydra"], "skill": {"fishing": 19}},
    "BOX_OF_FISHING_BAIT_WHALE": {"bestiary_any": ["water_hydra"], "skill": {"fishing": 19}},
    "WORM_BAIT": {"skill": {"fishing": 15}},
    "DWARVEN_COMPACTOR": {"collection": {"MITHRIL_ORE": 6}},
    "TESSELLATED_ENDER_PEARL": {"collection": {"ENDER_PEARL": 7}},
    "POTTED_CACTUS": {"collection": {"CACTUS": 8}},
    "BLOOD_STAINED_COINS": {"collection": {"HEMOVIBE": 5}},
    "BLOOD_SOAKED_COINS": {"collection": {"HEMOVIBE": 5}},
    "NULL_EDGE": {"slayer": {"enderman": 3}},
    "NULL_BLADE": {"slayer": {"enderman": 6}},
    "VERY_CRUDE_GABAGOOL": {"slayer": {"blaze": 1}},
    "FUEL_GABAGOOL": {"slayer": {"blaze": 1}},
    "HEAVY_GABAGOOL": {"slayer": {"blaze": 2}},
    "HYPERGOLIC_GABAGOOL": {"slayer": {"blaze": 4}},
    "MOLTEN_POWDER": {"slayer": {"blaze": 2}},
    "INFERNO_VERTEX": {"slayer": {"blaze": 3}},
    "INFERNO_APEX": {"slayer": {"blaze": 4}},
}


def _strip_colors(text: str) -> str:
    return COLOR_CODE_RE.sub("", text).strip()


def _parse_tier(token: str) -> int:
    if token.isdigit():
        return int(token)
    return ROMAN_MAP.get(token.upper(), 0)


def _norm_bz_id(raw_id: str, bz_ids: set[str]) -> str:
    cleaned = raw_id.strip()
    if cleaned in bz_ids:
        return cleaned
    colon_id = cleaned.replace("-", ":")
    if colon_id in bz_ids:
        return colon_id
    return cleaned


def _parse_crafting_slots(recipe: dict[str, Any], bz_ids: set[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for slot in ("A1", "A2", "A3", "B1", "B2", "B3", "C1", "C2", "C3"):
        val = str(recipe.get(slot) or "").strip()
        if not val:
            continue
        if ":" in val:
            raw_iid, raw_qty = val.rsplit(":", 1)
            qty = int(float(raw_qty))
        else:
            raw_iid, qty = val, 1
        iid = _norm_bz_id(raw_iid, bz_ids)
        counts[iid] = counts.get(iid, 0) + qty
    return counts


def _parse_forge_inputs(recipe: dict[str, Any], bz_ids: set[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for val in recipe.get("inputs") or []:
        s = str(val).strip()
        if not s:
            continue
        if ":" in s:
            raw_iid, raw_qty = s.rsplit(":", 1)
            qty = int(float(raw_qty))
        else:
            raw_iid, qty = s, 1
        iid = _norm_bz_id(raw_iid, bz_ids)
        counts[iid] = counts.get(iid, 0) + qty
    return counts


def _parse_requirements(
    item: dict[str, Any],
    is_forge: bool,
    col_name_to_id: dict[str, tuple[str, str]],
) -> tuple[dict[str, Any], str | None]:
    reqs: dict[str, Any] = {}
    inferred_cat: str | None = None

    slayer_raw = str(item.get("slayer_req") or "").strip()
    if slayer_raw and "_" in slayer_raw:
        prefix, lvl_str = slayer_raw.rsplit("_", 1)
        boss = SLAYER_PREFIX_MAP.get(prefix.upper())
        if boss and lvl_str.isdigit():
            reqs.setdefault("slayer", {})[boss] = int(lvl_str)
            inferred_cat = "Slayer Crafts"

    crafttext = _strip_colors(str(item.get("crafttext") or ""))
    if crafttext:
        body = re.sub(r"^Requires:?\s*", "", crafttext, flags=re.IGNORECASE).strip()
        for part in [p.strip() for p in body.split("&") if p.strip()]:
            m_hotm = re.match(r"^HotM\s+(\d+)$", part, re.IGNORECASE)
            if m_hotm:
                reqs["hotm"] = max(int(reqs.get("hotm") or 0), int(m_hotm.group(1)))
                continue

            m_slayer = re.match(
                r"^(Zombie|Spider|Wolf|Enderman|Blaze|Vampire)\s+Slayer\s+(\d+)$",
                part,
                re.IGNORECASE,
            )
            if m_slayer:
                boss = m_slayer.group(1).lower()
                reqs.setdefault("slayer", {})[boss] = max(
                    int((reqs.get("slayer") or {}).get(boss) or 0),
                    int(m_slayer.group(2)),
                )
                inferred_cat = "Slayer Crafts"
                continue

            m_col = re.match(r"^(.+?)\s+([IVX]+|\d+)$", part)
            if m_col:
                cname = m_col.group(1).strip().lower()
                tier = _parse_tier(m_col.group(2))
                if cname in col_name_to_id and tier > 0:
                    cid, col_cat = col_name_to_id[cname]
                    reqs.setdefault("collection", {})[cid] = max(
                        int((reqs.get("collection") or {}).get(cid) or 0),
                        tier,
                    )
                    if not inferred_cat:
                        inferred_cat = col_cat.title()

    if is_forge:
        reqs["forge"] = True
        reqs["hotm"] = max(int(reqs.get("hotm") or 0), 2)
        inferred_cat = "Dwarven Forge"

    # Parse hidden skill requirements embedded in item lore (e.g. "Requires Mining Skill 24")
    for raw_line in item.get("lore") or []:
        line = _strip_colors(str(raw_line))
        m_skill = re.search(
            r"Requires\s+(Mining|Fishing|Combat|Farming|Foraging|Enchanting|Alchemy|Carpentry|Taming|Hunting)\s+Skill\s+(\d+)",
            line,
            re.IGNORECASE,
        )
        if m_skill:
            sk = m_skill.group(1).lower()
            lvl = int(m_skill.group(2))
            reqs.setdefault("skill", {})[sk] = max(int((reqs.get("skill") or {}).get(sk) or 0), lvl)

    # Merge explicit hidden requirements not present in NEU crafttext
    oid = str(item.get("internalname") or "").strip()
    hidden = HIDDEN_REQUIREMENTS.get(oid)
    if hidden:
        for col_id, tier in (hidden.get("collection") or {}).items():
            reqs.setdefault("collection", {})[col_id] = max(
                int((reqs.get("collection") or {}).get(col_id) or 0),
                int(tier),
            )
        for boss, lvl in (hidden.get("slayer") or {}).items():
            reqs.setdefault("slayer", {})[boss] = max(
                int((reqs.get("slayer") or {}).get(boss) or 0),
                int(lvl),
            )
        for sk, lvl in (hidden.get("skill") or {}).items():
            reqs.setdefault("skill", {})[sk] = max(
                int((reqs.get("skill") or {}).get(sk) or 0),
                int(lvl),
            )
        if hidden.get("bestiary_any"):
            reqs["bestiary_any"] = list(hidden["bestiary_any"])

    return reqs, inferred_cat


def _categorize(item_id: str, req_cat: str | None, is_forge: bool) -> str:
    if is_forge:
        return "Dwarven Forge"
    if req_cat == "Slayer Crafts":
        return "Slayer Crafts"
    if item_id.startswith("ENCHANTMENT_"):
        return "Enchantments"
    if item_id.endswith("_GEM") or "GEMSTONE" in item_id:
        return "Gemstones"
    if "BAIT" in item_id:
        return "Fishing Baits"
    if "COMPACTOR" in item_id or "FUEL" in item_id or "LAVA_BUCKET" in item_id or "HOPPER" in item_id or "CATALYST" in item_id:
        return "Minion Upgrades & Fuel"
    if req_cat:
        return req_cat
    if item_id.startswith("ENCHANTED_"):
        return "Enchanted Materials"
    return "General Bazaar Crafts"


def sync_recipes(
    output_path: Path,
    cached_tarball: Path | None = None,
) -> dict[str, Any]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

    # 1. Fetch active Hypixel Bazaar product IDs
    bz_resp = session.get(HYPIXEL_BAZAAR_URL, timeout=20)
    bz_resp.raise_for_status()
    bz_data = bz_resp.json()
    if not bz_data.get("success"):
        raise RuntimeError("Hypixel Bazaar API returned success=false")
    bz_ids = set((bz_data.get("products") or {}).keys())

    # 2. Fetch official Hypixel SkyBlock collections schema
    col_resp = session.get(HYPIXEL_COLLECTIONS_URL, timeout=20)
    col_resp.raise_for_status()
    col_data = col_resp.json()
    col_name_to_id: dict[str, tuple[str, str]] = {}
    for cat_key, cat_info in (col_data.get("collections") or {}).items():
        for cid, cinfo in (cat_info.get("items") or {}).items():
            col_name_to_id[cinfo["name"].lower()] = (cid, cat_key)

    # 2b. Fetch official Hypixel SkyBlock items for NPC sell prices
    items_resp = session.get(HYPIXEL_ITEMS_URL, timeout=20)
    items_resp.raise_for_status()
    items_data = items_resp.json()
    if not items_data.get("success"):
        raise RuntimeError("Hypixel Items API returned success=false")
    npc_sell_prices: dict[str, float] = {}
    for item_obj in items_data.get("items") or []:
        iid = str(item_obj.get("id") or "").strip()
        npc_p = float(item_obj.get("npc_sell_price") or 0.0)
        if iid and npc_p > 0:
            npc_sell_prices[iid] = npc_p

    # 3. Load NEU repository tarball (from cache if provided and exists, else download fresh)
    if cached_tarball and cached_tarball.exists():
        tar_bytes = cached_tarball.read_bytes()
    else:
        tar_resp = session.get(NEU_TARBALL_URL, timeout=60)
        tar_resp.raise_for_status()
        tar_bytes = tar_resp.content
        if cached_tarball:
            cached_tarball.write_bytes(tar_bytes)

    # Pass 1: collect clean display names for all NEU items
    item_docs: list[dict[str, Any]] = []
    display_names: dict[str, str] = {}
    goal_catalog: list[dict[str, str]] = []
    seen_catalog_ids: set[str] = set()
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile() or "/items/" not in member.name or not member.name.endswith(".json"):
                continue
            fobj = tf.extractfile(member)
            if not fobj:
                continue
            doc = json.load(fobj)
            item_docs.append(doc)
            raw_id = str(doc.get("internalname") or "").strip()
            clean_name = _strip_colors(str(doc.get("displayname") or raw_id))
            if raw_id:
                normed = _norm_bz_id(raw_id, bz_ids)
                display_names[normed] = clean_name
                display_names[raw_id] = clean_name
                if normed not in seen_catalog_ids and clean_name and not raw_id.startswith("RUNE_") and not raw_id.endswith("_MONSTER"):
                    seen_catalog_ids.add(normed)
                    goal_catalog.append({"id": normed, "name": clean_name})

    # Pass 2: extract every crafting & forge recipe where output & ALL ingredients are on Bazaar
    seen_signatures: set[tuple[str, tuple[tuple[str, int], ...], int, bool]] = set()
    output_counts: dict[str, int] = {}
    parsed_recipes: list[dict[str, Any]] = []
    total_raw_recipes = 0

    for doc in item_docs:
        base_out_id = _norm_bz_id(str(doc.get("internalname") or ""), bz_ids)
        raw_list: list[tuple[str, dict[str, Any]]] = []
        if isinstance(doc.get("recipe"), dict):
            raw_list.append(("crafting", doc["recipe"]))
        for rec in doc.get("recipes") or []:
            if isinstance(rec, dict) and rec.get("type") in ("crafting", "forge"):
                raw_list.append((str(rec["type"]), rec))

        for rtype, rec in raw_list:
            total_raw_recipes += 1
            is_forge = rtype == "forge"
            out_id = _norm_bz_id(str(rec.get("overrideOutputId") or base_out_id), bz_ids)
            in_bz = out_id in bz_ids
            has_npc_sell = out_id in npc_sell_prices
            if not in_bz and not has_npc_sell:
                continue

            ing_counts = (
                _parse_forge_inputs(rec, bz_ids)
                if is_forge
                else _parse_crafting_slots(rec, bz_ids)
            )
            if not ing_counts or not all(iid in bz_ids for iid in ing_counts):
                continue

            # Exclude degenerate self-loops where an item crafts directly into itself with no change
            if len(ing_counts) == 1 and out_id in ing_counts:
                continue

            out_qty = max(1, int(float(rec.get("count") or 1)))
            sig = (out_id, tuple(sorted(ing_counts.items())), out_qty, is_forge)
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)

            reqs, req_cat = _parse_requirements(doc, is_forge=is_forge, col_name_to_id=col_name_to_id)
            output_counts[out_id] = output_counts.get(out_id, 0) + 1
            variant = output_counts[out_id]
            recipe_id = out_id if variant == 1 else f"{out_id}__V{variant}"
            base_name = display_names.get(out_id, out_id.replace("_", " ").title())
            recipe_name = base_name if variant == 1 else f"{base_name} (Alt {variant})"

            duration_sec = int(float(rec.get("duration") or 0)) if is_forge else 0
            forge_hours = round(duration_sec / 3600.0, 2) if duration_sec > 0 else None

            ingredients = [
                {
                    "item_id": iid,
                    "name": display_names.get(iid, iid.replace("_", " ").title()),
                    "qty": qty,
                }
                for iid, qty in sorted(ing_counts.items())
            ]

            sell_channel = "both" if (in_bz and has_npc_sell) else ("bazaar" if in_bz else "npc")
            parsed_recipes.append({
                "id": recipe_id,
                "output_id": out_id,
                "name": recipe_name,
                "category": _categorize(out_id, req_cat, is_forge),
                "recipe_type": rtype,
                "sell_channel": sell_channel,
                "npc_sell_price": round(npc_sell_prices[out_id], 2) if has_npc_sell else None,
                "output_qty": out_qty,
                "forge_hours": forge_hours,
                "requirements": reqs,
                "ingredients": ingredients,
            })

    parsed_recipes.sort(key=lambda r: (r["category"], r["name"]))

    payload = {
        "metadata": {
            "version": "2.1.0",
            "mode": "bazaar_craft_and_npc_sell",
            "source": "NotEnoughUpdates-REPO + Hypixel Bazaar & Items API",
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "daily_npc_cap": 640,
            "neu_items_scanned": len(item_docs),
            "total_neu_craft_forge_recipes": total_raw_recipes,
            "recipes_kept": len(parsed_recipes),
            "bazaar_output_recipes": sum(1 for r in parsed_recipes if r["sell_channel"] in ("bazaar", "both")),
            "npc_output_recipes": sum(1 for r in parsed_recipes if r["sell_channel"] in ("npc", "both")),
        },
        "npc_prices": NPC_PRICES,
        "recipes": parsed_recipes,
    }
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    catalog_path = output_path.parent / "item_catalog.json"
    goal_catalog.sort(key=lambda x: x["name"])
    catalog_path.write_text(json.dumps(goal_catalog, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync Bazaar-only NEU SkyBlock craft/forge recipes")
    parser.add_argument(
        "--output",
        default=str(Path(__file__).parent / "recipes.json"),
        help="Destination recipes.json path",
    )
    parser.add_argument(
        "--cache",
        default="/tmp/neu_master.tar.gz",
        help="Optional local tarball cache path",
    )
    args = parser.parse_args()
    result = sync_recipes(Path(args.output), cached_tarball=Path(args.cache) if args.cache else None)
    print(json.dumps(result["metadata"], indent=2))
