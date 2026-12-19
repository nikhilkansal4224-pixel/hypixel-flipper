"""Automated Hypixel SkyBlock player profile fetcher.

Resolves Minecraft Username <-> UUID via Mojang API and fetches active
SkyBlock profile data (liquid coins, slayer levels, collections, HotM/Forge,
and community upgrades) into profile_config.json.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

MOJANG_PROFILE_URL = "https://api.mojang.com/users/profiles/minecraft/{username}"
MOJANG_SESSION_URL = "https://sessionserver.mojang.com/session/minecraft/profile/{uuid}"
SKYCRYPT_PROFILE_URL = "https://sky.shiiyu.moe/api/v2/profile/{uuid}"
ELITE_PROFILES_URL = "https://api.eliteskyblock.com/profiles/{uuid}"
ELITE_PROFILE_DETAIL_URL = "https://api.eliteskyblock.com/profile/{uuid}/{profile_id}"

USER_AGENT = "HypixelSkyblockCraftFlipper/1.0 (+http://localhost:8765)"
UUID_RE = re.compile(r"^[0-9a-fA-F]{32}$")

# Infer minimum HotM level from unlocked perk nodes when API hotmLevel under-reports.
HOTM_NODE_MIN_TIER: dict[str, int] = {
    "mining_speed": 1,
    "mining_speed_boost": 2,
    "pickobulus": 2,
    "titanium_insanium": 2,
    "quick_forge": 2,
    "daily_powder": 2,
    "mining_fortune": 3,
    "luck_of_the_cave": 3,
    "crystallized": 3,
    "efficient_miner": 3,
    "mining_madness": 4,
    "seasoned_mineman": 4,
    "front_loaded": 4,
    "sky_mall": 5,
    "core_of_the_mountain": 5,
    "peak_of_the_mountain": 5,
    "mole": 6,
    "professional": 6,
    "lonesome_miner": 6,
    "great_explorer": 6,
    "fortunate": 6,
    "powder_buff": 7,
    "mining_speed_2": 7,
    "mining_fortune_2": 7,
}


def resolve_player(identifier: str, timeout: int = 10) -> tuple[str, str]:
    """Resolve a Minecraft username or UUID into (clean_uuid, canonical_username)."""
    cleaned = identifier.strip().replace("-", "")
    if not cleaned:
        raise ValueError("Minecraft username or UUID cannot be empty.")

    headers = {"User-Agent": USER_AGENT}
    if UUID_RE.match(cleaned):
        resp = requests.get(
            MOJANG_SESSION_URL.format(uuid=cleaned.lower()),
            headers=headers,
            timeout=timeout,
        )
        if resp.status_code == 200:
            data = resp.json()
            return data["id"].lower(), data["name"]
        return cleaned.lower(), cleaned

    resp = requests.get(
        MOJANG_PROFILE_URL.format(username=identifier.strip()),
        headers=headers,
        timeout=timeout,
    )
    if resp.status_code == 204 or resp.status_code == 404:
        raise ValueError(f"Minecraft player '{identifier}' not found via Mojang API.")
    resp.raise_for_status()
    data = resp.json()
    return data["id"].lower(), data["name"]


def _compute_bazaar_tax(bazaar_flipper_tier: int) -> float:
    """Return Bazaar sell tax rate (1.25% base, 1.125% at max tier 5)."""
    tier = max(0, min(5, int(bazaar_flipper_tier)))
    if tier >= 5:
        return 0.01125
    # 0.025% reduction per tier from 1.25% down to 1.125%
    return round(0.0125 - (tier * 0.00025), 6)


def _extract_from_skycrypt(uuid: str, username: str, timeout: int = 10) -> dict[str, Any]:
    """Try SkyCrypt public API first (per workspace rules)."""
    resp = requests.get(
        SKYCRYPT_PROFILE_URL.format(uuid=uuid),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    profiles = payload.get("profiles") or {}
    if not profiles:
        raise RuntimeError("SkyCrypt returned no profiles.")

    selected = next(
        (p for p in profiles.values() if p.get("current")),
        next(iter(profiles.values())),
    )
    data = selected.get("data") or {}
    purse = float(data.get("purse") or 0.0)
    bank_balance = float((data.get("banking") or {}).get("balance") or 0.0)

    slayer_raw = (data.get("slayer") or {}).get("slayers") or {}
    slayers = {
        name: {
            "level": int((info.get("level") or {}).get("currentLevel") or 0),
            "xp": int((info.get("level") or {}).get("xp") or 0),
        }
        for name, info in slayer_raw.items()
    }

    collections_raw = (data.get("collections") or {})
    collections: dict[str, int] = {}
    for cat in collections_raw.values():
        if isinstance(cat, dict):
            for item_id, cinfo in (cat.get("items") or {}).items():
                if isinstance(cinfo, dict):
                    collections[item_id] = int(cinfo.get("tier") or 0)

    mining_raw = data.get("mining") or {}
    hotm_level = int((mining_raw.get("core") or {}).get("tier", {}).get("level") or 0)
    forge = mining_raw.get("forge") or {}

    upgrades_raw = (selected.get("raw") or {}).get("community_upgrades", {}).get("upgrade_states") or []
    bz_tier = 0
    for st in upgrades_raw:
        if st.get("upgrade") == "bazaar_flipper":
            bz_tier = max(bz_tier, int(st.get("tier") or 0))

    return {
        "username": username,
        "uuid": uuid,
        "source": "skycrypt",
        "active_profile": {
            "profile_id": selected.get("profile_id"),
            "profile_name": selected.get("cute_name"),
            "game_mode": selected.get("game_mode") or "classic",
        },
        "economy": {
            "purse": round(purse, 2),
            "bank_balance": round(bank_balance, 2),
            "personal_bank": 0.0,
            "total_liquid_coins": round(purse + bank_balance, 2),
        },
        "slayers": slayers,
        "collections": collections,
        "skills": {
            k: int((v or {}).get("level") or 0)
            for k, v in ((data.get("skills") or {}).get("skills") or {}).items()
            if isinstance(v, dict)
        },
        "bestiary_kills": {},
        "mining": {
            "hotm_level": hotm_level,
            "reported_hotm_level": hotm_level,
            "peak_of_the_mountain": 0,
            "quick_forge_level": 0,
            "quick_forge_reduction": 0.0,
            "forge_unlocked": hotm_level >= 2 or bool(forge),
            "total_forge_slots": min(7, hotm_level + 1) if hotm_level >= 2 else (2 if forge else 0),
            "active_forge_slots": len(forge.get("processes") or []) if isinstance(forge, dict) else 0,
            "free_forge_slots": max(0, (min(7, hotm_level + 1) if hotm_level >= 2 else 0) - (len(forge.get("processes") or []) if isinstance(forge, dict) else 0)),
            "unlocked_nodes": {},
        },
        "upgrades": {
            "bazaar_flipper_tier": bz_tier,
            "bazaar_tax_rate": _compute_bazaar_tax(bz_tier),
            "community_upgrades": {},
        },
        "api_access": {"inventories": True, "collections": True, "skills": True},
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }


def _extract_from_eliteskyblock(uuid: str, username: str, timeout: int = 12) -> dict[str, Any]:
    """Fetch profile list + selected member details from EliteSkyblock public API."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    profiles_resp = requests.get(
        ELITE_PROFILES_URL.format(uuid=uuid), headers=headers, timeout=timeout
    )
    profiles_resp.raise_for_status()
    profiles = profiles_resp.json()
    if not isinstance(profiles, list) or not profiles:
        raise RuntimeError(f"No SkyBlock profiles found for {username} ({uuid}).")

    active = next(
        (p for p in profiles if p.get("selected") and not p.get("deleted")),
        next((p for p in profiles if not p.get("deleted")), profiles[0]),
    )
    profile_id = active["profileId"]

    detail_resp = requests.get(
        ELITE_PROFILE_DETAIL_URL.format(uuid=uuid, profile_id=profile_id),
        headers=headers,
        timeout=timeout,
    )
    detail_resp.raise_for_status()
    detail = detail_resp.json()

    purse = float(detail.get("purse") or 0.0)
    bank_balance = float(detail.get("bankBalance") or active.get("bankBalance") or 0.0)
    personal_bank = float(detail.get("personalBank") or 0.0)

    stats = detail.get("stats") or {}
    slayer_bosses = (stats.get("slayer") or {}).get("bosses") or {}
    slayers = {
        boss: {
            "level": int(info.get("level") or 0),
            "xp": int(info.get("xp") or 0),
        }
        for boss, info in slayer_bosses.items()
    }

    raw_tiers = detail.get("collectionTiers") or {}
    collections = {k: max(0, int(v)) for k, v in raw_tiers.items()}

    skill_levels_raw = ((stats.get("skills") or {}).get("levels")) or {}
    skills = {
        k: int((v or {}).get("level") or 0)
        for k, v in skill_levels_raw.items()
        if isinstance(v, dict)
    }

    raw_bestiary = ((detail.get("unparsed") or {}).get("bestiary") or {}).get("kills") or {}
    bestiary_kills: dict[str, int] = {}
    for mob_key, count in raw_bestiary.items():
        if not isinstance(count, (int, float)):
            continue
        # Strip trailing _<level> suffix from Hypixel bestiary keys (e.g. sea_walker_4 -> sea_walker)
        family = re.sub(r"_\d+$", "", str(mob_key).lower())
        bestiary_kills[family] = bestiary_kills.get(family, 0) + int(count)

    mining = stats.get("mining") or {}
    nodes = mining.get("nodes") or {}
    reported_hotm = int(mining.get("hotmLevel") or 0)
    inferred_hotm = max(
        [reported_hotm]
        + [HOTM_NODE_MIN_TIER.get(node, 1) for node, lvl in nodes.items() if int(lvl or 0) > 0]
    )
    forge_processes = mining.get("forgeProcesses") or []
    if forge_processes:
        inferred_hotm = max(inferred_hotm, 2)

    # Community upgrades from profile summary
    upgrade_states = (active.get("communityUpgrades") or {}).get("upgradeStates") or []
    community_upgrades: dict[str, int] = {}
    for st in upgrade_states:
        up_name = st.get("upgrade")
        tier = int(st.get("tier") or 0)
        if up_name:
            community_upgrades[up_name] = max(community_upgrades.get(up_name, 0), tier)

    bz_tier = community_upgrades.get("bazaar_flipper", 0)

    quick_forge_lvl = int(nodes.get("quick_forge") or 0)
    quick_forge_red = round(min(20, max(0, quick_forge_lvl)) * 0.015, 4)
    forge_unlocked = inferred_hotm >= 2 or bool(forge_processes)
    total_slots = min(7, inferred_hotm + 1) if inferred_hotm >= 2 else (2 if forge_processes else 0)
    active_slots = len(forge_processes)
    free_slots = max(0, total_slots - active_slots)

    dungeons_raw = stats.get("dungeons") or {}
    rift_raw = stats.get("rift") or {}
    sb_level = int((stats.get("miscStats") or {}).get("skyblockLevel") or 0)

    return {
        "username": username,
        "uuid": uuid,
        "source": "eliteskyblock",
        "attribution": "https://eliteskyblock.com/",
        "active_profile": {
            "profile_id": profile_id,
            "profile_name": detail.get("profileName") or active.get("profileName"),
            "game_mode": active.get("gameMode") or "classic",
            "skyblock_level": sb_level,
        },
        "economy": {
            "purse": round(purse, 2),
            "bank_balance": round(bank_balance, 2),
            "personal_bank": round(personal_bank, 2),
            "total_liquid_coins": round(purse + bank_balance + personal_bank, 2),
        },
        "slayers": slayers,
        "collections": collections,
        "skills": skills,
        "bestiary_kills": bestiary_kills,
        "dungeons": {
            "catacombs_level": int(dungeons_raw.get("catacombsLevel") or 0),
        },
        "rift": {
            "unlocked": sb_level >= 12 or bool(rift_raw.get("enigmaSoulsFound")) or bool(rift_raw.get("motesPurse")),
            "motes_purse": int(rift_raw.get("motesPurse") or 0),
            "enigma_souls": int(rift_raw.get("enigmaSoulsFound") or 0),
        },
        "mining": {
            "hotm_level": inferred_hotm,
            "reported_hotm_level": reported_hotm,
            "peak_of_the_mountain": int(mining.get("peakOfTheMountainLevel") or 0),
            "quick_forge_level": quick_forge_lvl,
            "quick_forge_reduction": quick_forge_red,
            "forge_unlocked": forge_unlocked,
            "total_forge_slots": total_slots,
            "active_forge_slots": active_slots,
            "free_forge_slots": free_slots,
            "unlocked_nodes": nodes,
        },
        "upgrades": {
            "bazaar_flipper_tier": bz_tier,
            "bazaar_tax_rate": _compute_bazaar_tax(bz_tier),
            "community_upgrades": community_upgrades,
        },
        "api_access": detail.get("api") or {},
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }


def fetch_profile(identifier: str) -> dict[str, Any]:
    """Resolve identifier and fetch active SkyBlock profile without writing to disk."""
    uuid, username = resolve_player(identifier)

    profile_data: dict[str, Any] | None = None
    errors: list[str] = []

    try:
        profile_data = _extract_from_skycrypt(uuid, username)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"skycrypt: {exc}")

    if profile_data is None:
        try:
            profile_data = _extract_from_eliteskyblock(uuid, username)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"eliteskyblock: {exc}")

    if profile_data is None:
        raise RuntimeError("Failed to fetch SkyBlock profile (" + "; ".join(errors) + ")")

    return profile_data


def fetch_and_save_profile(
    identifier: str, output_path: str | Path = "profile_config.json"
) -> dict[str, Any]:
    """Resolve identifier, fetch active SkyBlock profile, and persist profile_config.json."""
    profile_data = fetch_profile(identifier)
    out = Path(output_path)
    try:
        out.write_text(json.dumps(profile_data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        # Serverless runtimes (e.g. Vercel /var/task) are read-only; ignore disk write failures.
        pass
    return profile_data


if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "nikhilgod4224"
    cfg = fetch_and_save_profile(target, Path(__file__).parent / "profile_config.json")
    print(
        json.dumps(
            {
                "username": cfg["username"],
                "uuid": cfg["uuid"],
                "source": cfg["source"],
                "profile": cfg["active_profile"],
                "economy": cfg["economy"],
                "slayers": cfg["slayers"],
                "mining_summary": {
                    k: cfg["mining"][k]
                    for k in ("hotm_level", "reported_hotm_level", "quick_forge_level", "forge_unlocked", "active_forge_slots")
                },
                "upgrades": cfg["upgrades"],
                "collections_count": len(cfg["collections"]),
            },
            indent=2,
        )
    )
