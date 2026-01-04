import os
import json
import time
import re
import html
import hashlib
import traceback
from datetime import datetime, timezone, timedelta
from typing import List, Dict

import requests
from apscheduler.schedulers.blocking import BlockingScheduler
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()

FRUITYBLOX_STOCK_URL = "https://fruityblox.com/stock"
FRUITYBLOX_STOCK_ACTION_ID = "7f3b65417d845985e9409216aab95a4bab53d969b5"
FRUITYBLOX_ITEMS_ACTION_ID = "00c848b0aa37c10d0b33d0206cd4aad6311d29eaab"

NORMAL_RESET_HOURS = 4
MIRAGE_RESET_HOURS = 2
ITEMS_CACHE_TTL = 1800

STATE_FILE = os.getenv("STATE_FILE", "state.json").strip() or "state.json"
TIMEOUT = 25

RARITY_BY_KEY = {
    "rocket": "Common",
    "spin": "Common",
    "chop": "Common",
    "spring": "Common",
    "bomb": "Common",
    "smoke": "Common",
    "blade": "Common",
    "spike": "Uncommon",
    "flame": "Uncommon",
    "falcon": "Uncommon",
    "ice": "Uncommon",
    "sand": "Uncommon",
    "dark": "Uncommon",
    "diamond": "Rare",
    "light": "Rare",
    "rubber": "Rare",
    "barrier": "Rare",
    "ghost": "Rare",
    "magma": "Rare",
    "quake": "Rare",
    "buddha": "Legendary",
    "love": "Legendary",
    "spider": "Legendary",
    "sound": "Legendary",
    "phoenix": "Legendary",
    "portal": "Legendary",
    "rumble": "Legendary",
    "pain": "Legendary",
    "blizzard": "Legendary",
    "creation": "Legendary",
    "gravity": "Mythical",
    "shadow": "Mythical",
    "venom": "Mythical",
    "control": "Mythical",
    "spirit": "Mythical",
    "dragon": "Mythical",
    "leopard": "Mythical",
    "dough": "Mythical",
    "mammoth": "Mythical",
    "trex": "Mythical",
    "kitsune": "Mythical",
}

RARITY_ORDER = ["Mythical", "Legendary", "Rare", "Uncommon", "Common", "Unknown"]

_ITEMS_CACHE = {"ts": 0, "items": []}


def utc_ts(now: datetime = None) -> str:
    if now is None:
        now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%d %H:%M:%S UTC")


def load_state() -> Dict:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if "normal_hash" not in data and "last_normal_hash" in data:
        data["normal_hash"] = data["last_normal_hash"]
    if "mirage_hash" not in data and "last_mirage_hash" in data:
        data["mirage_hash"] = data["last_mirage_hash"]
    data.setdefault("normal_hash", "")
    data.setdefault("mirage_hash", "")
    data.setdefault("normal_mythic_hash", "")
    data.setdefault("mirage_mythic_hash", "")
    return data


def save_state(st: Dict) -> None:
    os.makedirs(os.path.dirname(STATE_FILE) or '.', exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def stable_hash(items: List[str]) -> str:
    s = json.dumps(sorted(items), ensure_ascii=False)
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def tg_send(text: str) -> None:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("[TG] BOT_TOKEN/CHANNEL_ID missing (.env)")
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    r = requests.post(
        url,
        data={
            "chat_id": CHANNEL_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        print("[TG] send failed:", r.status_code, r.text[:300])


def normalize_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def parse_action_json(text: str, want: str, required_keys: set = None) -> object:
    for line in text.splitlines():
        if ":" not in line:
            continue
        _, payload = line.split(":", 1)
        payload = payload.strip()
        if not payload or payload[0] not in "[{":
            continue
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if want == "list" and isinstance(data, list):
            return data
        if want == "dict" and isinstance(data, dict):
            if required_keys and not (required_keys & set(data.keys())):
                continue
            return data
        if want == "any":
            return data
    raise ValueError("No JSON payload found in server action response")


def call_fruityblox_action(action_id: str) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0",
        "accept": "text/x-component",
        "next-action": action_id,
        "content-type": "text/plain;charset=UTF-8",
        "origin": "https://fruityblox.com",
        "referer": "https://fruityblox.com/stock",
    }
    r = requests.post(FRUITYBLOX_STOCK_URL, headers=headers, data="[]", timeout=TIMEOUT)
    r.raise_for_status()
    return r.text


def fetch_fruityblox_stock() -> Dict[str, List[str]]:
    text = call_fruityblox_action(FRUITYBLOX_STOCK_ACTION_ID)
    data = parse_action_json(text, "dict", required_keys={"normal", "mirage"})
    normal = data.get("normal") or []
    mirage = data.get("mirage") or []
    if not isinstance(normal, list) or not isinstance(mirage, list):
        raise ValueError("Unexpected stock payload format")
    return {"normal": [str(x) for x in normal], "mirage": [str(x) for x in mirage]}


def fetch_fruityblox_items() -> List[Dict]:
    now = int(time.time())
    cached = _ITEMS_CACHE.get("items") or []
    if cached and now - _ITEMS_CACHE.get("ts", 0) < ITEMS_CACHE_TTL:
        return cached
    text = call_fruityblox_action(FRUITYBLOX_ITEMS_ACTION_ID)
    data = parse_action_json(text, "list")
    if not isinstance(data, list):
        raise ValueError("Unexpected items payload format")
    _ITEMS_CACHE["ts"] = now
    _ITEMS_CACHE["items"] = data
    return data


def build_catalog(items: List[Dict]) -> Dict[str, Dict]:
    catalog = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("category") != "fruit":
            continue
        name = item.get("name") or ""
        if not name:
            continue
        key = normalize_key(name)
        catalog[key] = item
        slug = item.get("slug")
        if slug:
            catalog[normalize_key(slug)] = item
    return catalog


def get_rarity(name: str, item: Dict = None) -> str:
    key = normalize_key(name)
    rarity = RARITY_BY_KEY.get(key)
    if not rarity and item:
        raw = item.get("rarity") or ""
        if raw:
            rarity = raw.strip().title()
    return rarity or "Unknown"


def is_mythic(name: str, item: Dict = None) -> bool:
    return get_rarity(name, item) == "Mythical"


def format_price(item: Dict) -> str:
    if not item:
        return ""
    money = int(item.get("moneyPrice") or 0)
    robux = int(item.get("robuxPrice") or 0)
    parts = []
    if money > 0:
        parts.append(f"Beli {money:,}")
    if robux > 0:
        parts.append(f"Robux {robux:,}")
    return " | ".join(parts)


def format_stock_lines(items: List[str], catalog: Dict[str, Dict]) -> List[str]:
    lines = []
    for name in items:
        key = normalize_key(name)
        item = catalog.get(key)
        rarity = get_rarity(name, item)
        tag = f"[{rarity.upper()}]" if rarity != "Unknown" else "[UNKNOWN]"
        if rarity == "Mythical":
            tag = f"<b>{tag}</b>"
        price = format_price(item)
        safe_name = html.escape(name)
        line = f"- <b>{safe_name}</b> {tag}"
        if price:
            line += f" | {price}"
        lines.append(line)
    return lines


def format_rarity_summary(items: List[str], catalog: Dict[str, Dict]) -> str:
    counts = {r: 0 for r in RARITY_ORDER}
    for name in items:
        key = normalize_key(name)
        item = catalog.get(key)
        rarity = get_rarity(name, item)
        counts[rarity] = counts.get(rarity, 0) + 1
    parts = [f"{r} {counts[r]}" for r in RARITY_ORDER if counts.get(r, 0) > 0]
    return " | ".join(parts)


def next_reset_utc(interval_hours: int, now: datetime) -> datetime:
    base = now.replace(minute=0, second=0, microsecond=0)
    next_hour = (base.hour // interval_hours + 1) * interval_hours
    if next_hour >= 24:
        base += timedelta(days=1)
        next_hour -= 24
    return base.replace(hour=next_hour)


def format_duration(seconds: int) -> str:
    if seconds < 0:
        seconds = 0
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_stock_section(
    title: str,
    items: List[str],
    catalog: Dict[str, Dict],
    interval_hours: int,
    now: datetime,
) -> List[str]:
    reset_at = next_reset_utc(interval_hours, now)
    remaining = int((reset_at - now).total_seconds())
    summary = format_rarity_summary(items, catalog)
    lines = format_stock_lines(items, catalog)
    parts = [
        f"<b>{title}</b>",
        f"Next reset: {reset_at.strftime('%Y-%m-%d %H:%M UTC')} (in {format_duration(remaining)})",
    ]
    if summary:
        parts.append(f"Rarity mix: {summary}")
    parts.append("")
    parts.extend(lines if lines else ["- No stock data."])
    return parts


def format_combined_message(
    normal_items: List[str],
    mirage_items: List[str],
    catalog: Dict[str, Dict],
) -> str:
    now = datetime.now(timezone.utc)
    parts = [
        "<b>Blox Fruits Stock</b>",
        f"<i>{utc_ts(now)}</i>",
        "",
    ]
    parts.extend(format_stock_section("Normal Dealer", normal_items, catalog, NORMAL_RESET_HOURS, now))
    parts.append("")
    parts.extend(format_stock_section("Mirage Dealer", mirage_items, catalog, MIRAGE_RESET_HOURS, now))
    parts.append("")
    parts.append("Source: FruityBlox")
    return "\n".join(parts)


def format_mythic_message(title: str, items: List[str], catalog: Dict[str, Dict]) -> str:
    now = datetime.now(timezone.utc)
    lines = format_stock_lines(items, catalog)
    parts = [
        f"<b>MYTHIC ALERT - {title}</b>",
        f"<i>{utc_ts(now)}</i>",
        "",
        *lines,
    ]
    return "\n".join(parts)


def run_combined_job() -> None:
    try:
        stock = fetch_fruityblox_stock()
        normal_items = stock.get("normal", [])
        mirage_items = stock.get("mirage", [])
        if not normal_items and not mirage_items:
            print("[stock] 0 items")
            return

        catalog = {}
        try:
            catalog = build_catalog(fetch_fruityblox_items())
        except Exception as e:
            print("[catalog] ERROR:", repr(e))

        st = load_state()
        state_changed = False

        normal_hash = stable_hash(normal_items)
        mirage_hash = stable_hash(mirage_items)
        if normal_hash != st.get("normal_hash", "") or mirage_hash != st.get("mirage_hash", ""):
            tg_send(format_combined_message(normal_items, mirage_items, catalog))
            st["normal_hash"] = normal_hash
            st["mirage_hash"] = mirage_hash
            state_changed = True
            print("[stock] sent", len(normal_items) + len(mirage_items), "items")
        else:
            print("[stock] no changes")

        normal_mythics = [
            name for name in normal_items if is_mythic(name, catalog.get(normalize_key(name)))
        ]
        normal_mythic_hash = stable_hash(normal_mythics)
        if normal_mythic_hash != st.get("normal_mythic_hash", ""):
            if normal_mythics:
                tg_send(format_mythic_message("Normal Dealer", normal_mythics, catalog))
            st["normal_mythic_hash"] = normal_mythic_hash
            state_changed = True

        mirage_mythics = [
            name for name in mirage_items if is_mythic(name, catalog.get(normalize_key(name)))
        ]
        mirage_mythic_hash = stable_hash(mirage_mythics)
        if mirage_mythic_hash != st.get("mirage_mythic_hash", ""):
            if mirage_mythics:
                tg_send(format_mythic_message("Mirage Dealer", mirage_mythics, catalog))
            st["mirage_mythic_hash"] = mirage_mythic_hash
            state_changed = True

        if state_changed:
            save_state(st)

    except Exception as e:
        print("[stock] ERROR:", repr(e))
        traceback.print_exc()


def job_stock() -> None:
    run_combined_job()


if __name__ == "__main__":
    print("BOT STARTED", utc_ts())
    job_stock()

    sched = BlockingScheduler(timezone="UTC")
    sched.add_job(job_stock, "interval", hours=MIRAGE_RESET_HOURS, id="stock_2h", max_instances=1, coalesce=True)

    print("[scheduler] started: combined=2h")
    sched.start()
