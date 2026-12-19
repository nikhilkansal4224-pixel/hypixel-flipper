# Hypixel SkyBlock — Fast & Instant Money-Making Methods
*(Excludes Auction House flipping, long-term investments, Forge timers, Kat pet upgrades, and passive Minion setups.)*

---

## 1. Market & Flipping Methods (Fast Turnaround)

### A. Bazaar-to-Bazaar (BZ → BZ) Order Flipping
* **How it works:** Place a **Buy Order** slightly above the current highest buy order for a high-volume item. Once filled, immediately list a **Sell Offer** slightly below the lowest sell offer.
* **Requirements:** SkyBlock Level 7 (Bazaar unlock).
* **Tax & Margin Rule:** Deduct the Bazaar tax (default `1.25%`; down to `1.125%` or `1.0%` with the Bazaar Flipper profile upgrade from Elizabeth).
* **Formula:** `Net Profit = (Sell Offer Price * (1 - Tax)) - Buy Order Price`
* **Best Practices:** Prioritize items with high 7-day moving volume (`movingWeek`) so orders fill within minutes rather than hours.

### B. Bazaar-to-Bazaar Craft Flipping
* **How it works:** Buy raw materials via Bazaar buy orders (or instant buy if margins hold), craft them into a higher-tier enchanted/upgraded item using your unlocked recipes, and sell the crafted output on the Bazaar.
* **Requirements:** Unlocked Collection/Slayer recipe for the output item.
* **Formula:** `Net Profit = (Output Sell Price * (1 - Tax)) - Sum(Ingredient Buy Price * Qty)`
* **Best Practices:** Use `/craft` or a Personal Compactor (where applicable) to craft bulk batches quickly.

### C. Bazaar-to-NPC (BZ → NPC) Flipping *(Zero-Risk Floor)*
* **How it works:** Buy an item on the Bazaar (ideally via Buy Order, or Instant Buy when `Buy Price < NPC Sell Price`) and sell it directly to any Hub NPC (e.g., Merchant, Trades menu, or `/sell` via Booster Cookie).
* **Why it's fast & safe:** NPC sell prices are **fixed** and **tax-free**. There is zero risk of getting undercut while selling.
* **Formula:** `Net Profit = (NPC Sell Price - BZ Buy Price) * Quantity`
* **Daily Cap:** Players have a daily NPC sell limit (`200M coins` base for most profiles).
* **API Mapping:** Compare `quick_status.buyPrice` (or lowest sell offer for insta-buy) from `api.hypixel.net/v2/skyblock/bazaar` against `npc_sell_price` from `api.hypixel.net/v2/resources/skyblock/items`.

### D. NPC-to-Bazaar (NPC → BZ) Daily Flipping
* **How it works:** Buy daily-limited items from Hub NPCs (e.g., Builder, Adventurer, Mine Merchant, Farm Merchant, Lumber Merchant, Alchemist) and resell them immediately on the Bazaar.
* **Daily Cap:** `640 items` per day per item type across standard Hub shops (resets daily at 12:00 AM UTC).
* **Formula:** `Net Profit = (BZ Sell Price * (1 - Tax)) - NPC Buy Price`
* **Execution:** Takes ~2–5 minutes once per day for guaranteed quick profit.

### E. Bazaar Craft-to-NPC (BZ → Craft → NPC) Flipping
* **How it works:** Buy raw materials from the Bazaar (via Buy Order or Instant Buy), craft them into an unlocked item using `/craft` or a Personal Compactor, and sell the crafted output directly to any Hub NPC.
* **Why it works:** Even items not traded on the Bazaar (or items priced below NPC floor) can yield **zero-tax** profit against their fixed `npc_sell_price`.
* **Formula:** `Net Profit = (NPC Sell Price * Output Qty) - Sum(Ingredient BZ Cost * Qty)`
* **Daily Cap:** Shares the `200M coins/day` NPC sell limit; watch stackability (`x1` vs `x16` vs `x64`) for inventory trips.

---

## 2. Farming & The Garden (Consistent, Low Setup Time)
* **How it works:** Unlock the Garden at SkyBlock Level 5, plant straight-line crop plots (Wheat, Sugar Cane, Mushrooms, Nether Wart, Cactus, etc.), and farm continuously while selling straight to the Bazaar or NPC.
* **Pest Farming:** Clear pests spawning on your Garden plots for quick valuable drops (crops, rare books, pet items).
* **Garden Visitors:** Fulfill NPC visitor trade orders on your Garden for Copper, Farming XP, and rare drop rewards (like Overgrown Grass or Green Bandana).
* **Speed:** Instant liquidation to NPC or Bazaar right after harvesting.

---

## 3. Mining (Active Resource & Gemstone Gathering)
* **How it works:** Mine active resources using Mining Fortune and Pristine and immediately sell outputs to the NPC or Bazaar.
* **Fastest Active Sub-Methods:**
  * **Resource Mining:** Coal, Flint, Endstone, or Mithril (minimal setup needed for early/mid-game).
  * **Gemstone Mining:** Ruby, Jade, Sapphire, or Jasper in the Crystal Hollows / Glacite Tunnels.
  * **Glacite Mineshafts:** Late-game shafts (HotM 7) farmed for fossils, corpses, and minerals.
* **Speed:** Instant cash-out via Bazaar or NPC sell.

---

## 4. Combat, Dungeons & Slayers (Active Grinds)
* **Zealot Grinding (The End):** Kill Zealots / Zealot Bruisers for Summoning Eyes and sell them instantly on the Bazaar.
* **Arachne (Spider's Den):** Leech or summon Arachne bosses for Soul String, Arachne's Calling, and vendor-able loot.
* **Automaton Grinding (Crystal Hollows):** Kill Automatons for the 6 robot parts and sell directly on the Bazaar.
* **Frag Running (Dungeons):** Enter solo F7 (or similar floors), rush the Blood Room, kill the giant, collect the fragment, and leave immediately.
* **Catacombs Floor Clears:** Active Dungeon runs opening profitable chests (instant coin/item returns once sold).
* **Slayer Bosses:** Rapidly spawn and kill Revenant, Tarantula, Sven, Voidgloom, or Blaze bosses for drops.
* **Ghost Grinding (Dwarven Mines):** Farm Ghosts in The Mist for direct coin drops, Sorrow, and Plasma.
* **Kuudra (Crimson Isle):** High-tier boss fights for fast end-game loot drops.

---

## 5. The Rift Dimension (Zero Main-Profile Gear Required)
* **How it works:** Enter the Rift (accessible for free on a cooldown or via Grand Experience Bottle). Because main-profile gear and purse don't carry over, anyone can start making coins immediately.
* **Fast Methods:**
  * **Rift Snakes** (Living Cave)
  * **Berberis Blowgun Farming**
  * **Highlite Mining**
  * **Gecko Hunting**
  * **Vampire Slayer** (converting drops into main-server tradable items)

---

## 6. Fishing & Foraging/Hunting
* **Active Fishing / Lava Fishing:** Catching sea creatures and trophy fish (especially strong during Marina mayor events) and selling drops on the Bazaar.
* **Foraging & Hunting:** Gathering logs and hunting attribute shards / Moonglade Sea Creatures for direct Bazaar sales.

---

## 7. Quick Daily Checks (Under 5 Minutes Each)
* **Experimentation Table:** Complete daily Superpairs on your private island (Enchanting 10+) for a chance at high-value Enchanted Books.
* **Matriarch Heavy Pearls:** Quick daily run inside the Crimson Isle Belly of the Beast for Heavy Pearls.
* **Jacob's Farming Contests:** Hop into 20-minute contests when your main crop is active for medals and turbo books.