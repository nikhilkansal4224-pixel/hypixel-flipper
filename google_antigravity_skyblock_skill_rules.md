---
name: hypixel-skyblock-craft-flipper
description: Autonomous Hypixel SkyBlock market analyzer, auto-profile fetcher, and live craft-flip dashboard builder.
---

# Antigravity Workspace Rules: Hypixel SkyBlock Craft Flipper

## 1. Automated Player Profile Lookup (UID / Username)
Never ask the user to manually list their purse, collections, or slayer levels. Only ask for their **Minecraft Username or UUID**, then resolve their stats programmatically:
* **Username to UUID (Mojang API):** `https://api.mojang.com/users/profiles/minecraft/{USERNAME}`
* **SkyBlock Profile Data (SkyCrypt Public API):** `https://sky.shiiyu.moe/api/v2/profile/{UUID}`
  * Extract the active profile (`current: true`), liquid `purse`, `slayer` levels, `collections`, `mining` (HotM/Forge), and community `upgrades` (to check Bazaar tax reduction).
  * Store the parsed profile into `profile_config.json` and include a "Refresh Profile" button in the UI.

## 2. Live Market Data Endpoints
Never guess prices. Write and execute Python scripts to fetch live JSON data from keyless public endpoints:
* **Hypixel Public Bazaar API:** `https://api.hypixel.net/v2/skyblock/bazaar`
* **Moulberry's Lowest BIN JSON:** `https://moulberry.codes/lowestbin.json`
* **Coflnet Auction House / Volume API:** `https://sky.coflnet.com/api/item/price/{ITEM_TAG}/bin`

## 3. SkyBlock Economic & Calculation Rules
Any code, dashboard, or CLI output generated MUST strictly enforce these game rules:

### A. Material Sourcing
* **Bazaar Buy Orders vs. Insta-Buy:** Compute both, defaulting profit margins to **Buy Orders** while displaying **Insta-Buy** costs as a "Fast Craft" option.
* **NPC Arbitrage:** Check if base items (e.g., Packed Ice, Flint, Quartz, Cobblestone, Coal) are cheaper via NPCs than Bazaar Buy Orders, factoring in the **640 daily NPC purchase cap**.

### B. Mandatory Tax & Fee Deductions
* **Bazaar Tax:** Deduct `1.25%` from sell revenue (or `1.125%` if the user's fetched profile has max Bazaar Flipper upgrade).
* **Auction House (BIN) Fees:**
  * `< 1,000,000` coins: `1%` listing fee
  * `1,000,000` to `9,999,999` coins: `2%` listing fee
  * `10,000,000` to `99,999,999` coins: `2.5%` listing fee
  * `>= 100,000,000` coins: `3.5%` listing fee
  * **Claiming Tax:** Deduct an additional `1%` when claiming any sold BIN auction over `1,000,000` coins.

### C. Core Formulas
$$\text{Net Profit} = (\text{Sell Price} - \text{Taxes/Fees}) - \text{Total Material Cost}$$
$$\text{ROI (\%)} = \left( \frac{\text{Net Profit}}{\text{Total Material Cost}} \right) \times 100$$

## 4. Anti-Manipulation & Liquidity Guardrails
Automatically flag or filter out:
* **Low Volume Traps:** Items with fewer than 5–10 daily sales on AH or low Bazaar moving-week volume.
* **BIN Manipulation:** Items where `Lowest BIN` is more than `35%` cheaper or more expensive than `Second-Lowest BIN`.