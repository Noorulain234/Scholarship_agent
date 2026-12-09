"""
Scholarship Agent
-----------------
Proactive agent: har kuch ghanton baad khud scholarships dhoondta hai,
AI (Gemini) se check karwata hai ke aap ke liye relevant hai ya nahi,
aur Telegram par link ke saath notify karta hai.

Agent loop:  OBSERVE (feeds parho) -> THINK (AI se filter) -> ACT (Telegram) -> REMEMBER (seen.json)
"""

import html
import json
import logging
import os
import socket
import time

# --- Network fix: sirf IPv4 use karo (WSL/IPv6 "Network is unreachable" masle ke liye)
_orig_getaddrinfo = socket.getaddrinfo
def _ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
socket.getaddrinfo = _ipv4_only
socket.setdefaulttimeout(30)  # koi slow website agent ko atka na sake

import feedparser
import requests
from google import genai

# ---------------- Settings (.env file se aati hain) ----------------
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
CHECK_EVERY_HOURS = float(os.getenv("CHECK_EVERY_HOURS", "6"))
MAX_PER_RUN = int(os.getenv("MAX_PER_RUN", "20"))  # free tier limit ke liye
DATA_FILE = os.getenv("DATA_FILE", "/data/seen.json")
RUN_ONCE = os.getenv("RUN_ONCE", "false").lower() == "true"  # testing ke liye

MY_PROFILE = os.getenv(
    "MY_PROFILE",
    "Pakistani student looking for fully or partially funded scholarships "
    "(Bachelors/Masters) in Pakistan or abroad.",
)

# ---------------- Sources (yahan aur websites add kar sakte hain) ----------------
# Har site ka RSS feed use kar rahe hain - scraping se bohat aasaan aur stable.
FEEDS = [
    # Pakistan
    "https://news.google.com/rss/search?q=scholarship+Pakistan+apply&hl=en-PK&gl=PK&ceid=PK:en",
    "https://news.google.com/rss/search?q=HEC+scholarship&hl=en-PK&gl=PK&ceid=PK:en",
    # International
    "https://www.scholars4dev.com/feed/",
    "https://opportunitydesk.org/feed/",
    "https://news.google.com/rss/search?q=fully+funded+scholarship+international+students&hl=en&gl=US&ceid=US:en",
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s")
log = logging.getLogger("agent")
ai = genai.Client(api_key=GEMINI_KEY)


# ---------------- MEMORY ----------------
def load_seen() -> set:
    try:
        with open(DATA_FILE) as f:
            return set(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def save_seen(seen: set) -> None:
    os.makedirs(os.path.dirname(DATA_FILE) or ".", exist_ok=True)
    with open(DATA_FILE, "w") as f:
        json.dump(sorted(seen), f)


# ---------------- OBSERVE ----------------
def fetch_items() -> list[dict]:
    items = []
    for url in FEEDS:
        try:
            feed = feedparser.parse(url)
            for e in feed.entries[:15]:
                items.append({
                    "title": e.get("title", ""),
                    "link": e.get("link", ""),
                    "summary": e.get("summary", "")[:800],
                })
            log.info("Fetched %d items from %s", len(feed.entries), url[:60])
        except Exception as ex:
            log.warning("Feed failed %s: %s", url, ex)
    return items


# ---------------- THINK ----------------
PROMPT = """You are a scholarship-hunting agent.
User profile: {profile}

Look at this item from a website/news feed:
Title: {title}
Text: {summary}
Link: {link}

Reply ONLY with JSON in this exact shape:
{{"is_scholarship": true/false,
  "relevant": true/false,
  "name": "short scholarship name",
  "country": "where it is",
  "level": "Bachelors/Masters/PhD/etc or Unknown",
  "funding": "Fully funded / Partial / Unknown",
  "deadline": "date or Unknown",
  "summary": "one or two simple sentences"}}

is_scholarship = true only if this is an actual scholarship/fellowship people can apply for
(not general news). relevant = true only if it fits the user profile."""


def analyze(item: dict) -> dict | None:
    resp = ai.models.generate_content(
        model=MODEL,
        contents=PROMPT.format(profile=MY_PROFILE, **item),
        config={"response_mime_type": "application/json"},
    )
    return json.loads(resp.text)


# ---------------- ACT ----------------
def send_telegram(text: str) -> None:
    r = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=20,
    )
    if not r.ok:
        log.warning("Telegram error: %s", r.text)


def format_message(info: dict, link: str) -> str:
    e = lambda s: html.escape(str(s or "Unknown"))
    return (
        f"🎓 <b>{e(info.get('name'))}</b>\n"
        f"🌍 {e(info.get('country'))}  |  📚 {e(info.get('level'))}\n"
        f"💰 {e(info.get('funding'))}\n"
        f"⏰ Deadline: {e(info.get('deadline'))}\n\n"
        f"{e(info.get('summary'))}\n\n"
        f'🔗 <a href="{html.escape(link)}">Apply / Details</a>'
    )


# ---------------- AGENT LOOP ----------------
def run_once() -> None:
    seen = load_seen()
    new_items = [i for i in fetch_items() if i["link"] and i["link"] not in seen]
    log.info("%d new items to check", len(new_items))

    sent = 0
    for item in new_items[:MAX_PER_RUN]:
        try:
            info = analyze(item)
        except Exception as ex:
            log.warning("AI failed for %s: %s", item["title"][:50], ex)
            continue  # seen mein nahi daala, agli dafa dobara try hoga

        seen.add(item["link"])
        if info and info.get("is_scholarship") and info.get("relevant"):
            send_telegram(format_message(info, item["link"]))
            sent += 1
        time.sleep(4)  # Gemini free tier rate limit

    save_seen(seen)
    log.info("Run done. Sent %d notifications.", sent)


def main() -> None:
    send_telegram("🤖 Scholarship Agent start ho gaya. Main khud check karta rahunga!")
    while True:
        try:
            run_once()
        except Exception:
            log.exception("Run failed")
        if RUN_ONCE:
            break
        log.info("Sleeping %.1f hours...", CHECK_EVERY_HOURS)
        time.sleep(CHECK_EVERY_HOURS * 3600)


if __name__ == "__main__":
    main()