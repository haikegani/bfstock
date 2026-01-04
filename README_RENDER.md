# Blox Stock Bot — deploy to Render

## What this is
A Python worker that checks FruityBlox stock and posts updates to a Telegram channel.

## Local run
1. Install deps:
   - `python -m pip install -r requirements.txt`
2. Create `.env` from `.env.example` and fill values.
3. Run:
   - `python bot.py`

## Deploy on Render (recommended)
### Option A — Auto via `render.yaml` (easiest)
1. Push this repo to GitHub.
2. In Render: **New** → **Blueprint** → select your repo.
3. Render will create a **Worker** service.
4. Set env vars (Render will prompt):
   - `BOT_TOKEN`
   - `CHANNEL_ID`

### Option B — Manual
1. Render: **New** → **Background Worker**.
2. Connect repo.
3. Build command: `pip install -r requirements.txt`
4. Start command: `python bot.py`
5. Add env vars:
   - `BOT_TOKEN`
   - `CHANNEL_ID`
   - (optional) `STATE_FILE=/var/data/state.json`
6. (optional but recommended) Add a **Disk**:
   - Mount Path: `/var/data`
   - Size: 1GB

## Notes
- This is a *worker* (no web server). Do **not** create a Web Service.
- If you don’t attach a disk, `state.json` is ephemeral and the bot can repost after restarts.
