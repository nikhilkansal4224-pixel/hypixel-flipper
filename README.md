# Hypixel SkyBlock Craft Flipper

Split into two standalone deployable directories:

- `api/` — Python HTTP API backend (Bazaar craft flips, Craft → NPC, BZ → NPC, NPC → BZ daily buyouts, Profit Roadmap, profile sync, CORS enabled) for **Render**.
- `frontend/` — Static HTML/JS dashboard UI for **Vercel**.

---

## 1. Deploy `api/` to Render
Create a **Web Service** on Render pointing to this repository:
- **Root Directory:** `api`
- **Runtime:** Python 3
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python server.py`

Render automatically injects `PORT` and `RENDER=true` (binding `0.0.0.0:$PORT` with CORS enabled).

---

## 2. Deploy `frontend/` to Vercel
Import this repository on Vercel:
- **Root Directory:** `frontend`
- **Framework Preset:** Other (Static Site)

After deploying, connect the frontend to your Render API in **one of two ways**:
1. **In code (`frontend/config.js`):** set `window.FLIPPER_API_URL = "https://your-api.onrender.com";` and push, **or**
2. **In browser:** click **🔌 API** in the top bar (or open `?api=https://your-api.onrender.com`) — saved in `localStorage`.

---

## 3. Run Locally
```bash
./flipper.sh           # Start local server & open dashboard at http://127.0.0.1:8765
./flipper.sh --methods # CLI fast money-making methods & BZ/NPC summary
./flipper.sh --goal 100M
./flipper.sh stop      # Stop local server
```
