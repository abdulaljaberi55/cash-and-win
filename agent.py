import os
import time
import json
import requests
import feedparser
from datetime import datetime, timezone, timedelta
from google import genai
from google.genai import types

# 1. API Keys & Channel IDs
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
VIP_CHANNEL_ID = os.environ.get("VIP_CHANNEL_ID", "")
PUBLIC_CHANNEL_ID = os.environ.get("PUBLIC_CHANNEL_ID", "")

client = genai.Client(api_key=GEMINI_API_KEY)

# 2. Full RSS Feed URLs constructed safely
REDDIT_BASE = "https://www." + "https://reddit.com"
SOURCES = [
    {"category": "Paid Gigs & Freelance", "platform": "Reddit (r/slavelabour)", "url": REDDIT_BASE + "slavelabour/new/.rss"},
    {"category": "Paid Gigs & Freelance", "platform": "Reddit (r/forhire)", "url": REDDIT_BASE + "forhire/new/.rss"},
    {"category": "Giveaways & Cash Prizes", "platform": "Reddit (r/giveaways)", "url": REDDIT_BASE + "giveaways/new/.rss"},
    {"category": "Giveaways & Cash Prizes", "platform": "Reddit (r/sweepstakes)", "url": REDDIT_BASE + "sweepstakes/new/.rss"},
    {"category": "Free Trips & Travel Grants", "platform": "Reddit (r/volunteer)", "url": REDDIT_BASE + "volunteer/new/.rss"},
    {"category": "Free Trips & Travel Grants", "platform": "Reddit (r/TravelHacks)", "url": REDDIT_BASE + "TravelHacks/new/.rss"},
]

SEEN_FILE = "seen_urls.txt"
QUEUE_FILE = "pending_public.json"

def load_seen_urls():
    if not os.path.exists(SEEN_FILE):
        return set()
    with open(SEEN_FILE, "r", encoding="utf-8") as f:
        return set(line.strip() for line in f if line.strip())

def save_seen_url(url):
    with open(SEEN_FILE, "a", encoding="utf-8") as f:
        f.write(url + "\n")

def load_queue():
    if not os.path.exists(QUEUE_FILE):
        return []
    with open(QUEUE_FILE, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

def save_queue(queue):
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, ensure_ascii=False, indent=2)

def fetch_recent_posts():
    seen = load_seen_urls()
    recent_items = []
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    # Reddit requires a unique descriptive User-Agent to avoid 429 blocks
    headers = {"User-Agent": "python:CashAndWinsOpportunityScout:v2.0 (by /u/OpportunityHunterBot)"}

    for src in SOURCES:
        try:
            resp = requests.get(src["url"], headers=headers, timeout=15)
            if resp.status_code != 200:
                print(f"Warning: {src['platform']} returned status {resp.status_code}")
                continue
            feed = feedparser.parse(resp.content)
            print(f"Checked {src['platform']}: {len(feed.entries)} total entries found.")
            for entry in feed.entries[:10]:
                link = entry.get("link", "").strip()
                if not link or link in seen:
                    continue

                published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
                if published_parsed:
                    pub_dt = datetime.fromtimestamp(time.mktime(published_parsed), tz=timezone.utc)
                    if pub_dt < cutoff:
                        continue

                recent_items.append({
                    "category": src["category"],
                    "platform": src["platform"],
                    "title": entry.get("title", ""),
                    "summary": entry.get("summary", "")[:1000],
                    "link": link
                })
        except Exception as e:
            print(f"Error fetching {src['platform']}: {e}")

    return recent_items

def evaluate_opportunity(item):
    prompt = f"""
    You are an expert opportunity scout and fraud detector.
    Analyze the following post:
    - Category: {item['category']}
    - Platform: {item['platform']}
    - Title: {item['title']}
    - Details: {item['summary']}

    Instructions:
    1. Rate the legitimacy and value of this opportunity from 1 to 10. Reject any post that asks applicants to pay upfront fees, looks like spam/scam, or is a [For Hire] post where someone is offering their own services (only accept [Hiring] posts, real giveaways/prizes, or genuine free trip/grant opportunities).
    2. If the score is 6 or higher, write a clear, engaging, and well-formatted post in English ready for a Telegram channel. Highlight the reward/payout, deadline (if mentioned), and exact action needed to apply. Use clean bullet points and emojis. Use only <b> or <i> HTML tags if formatting is needed; do not use <br> or unsupported HTML tags.

    Return the output strictly in this JSON format:
    {{
        "score": 8,
        "is_valid": true,
        "telegram_post": "Formatted English post text"
    }}
    """
    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2
            )
        )
        return json.loads(response.text)
    except Exception as e:
        print(f"AI evaluation error: {e}")
        return {"score": 0, "is_valid": False, "telegram_post": ""}

def send_to_telegram(chat_id, text):
    if not chat_id or not TELEGRAM_BOT_TOKEN:
        print("Error: Missing TELEGRAM_BOT_TOKEN or CHAT_ID in Secrets.")
        return False
    tg_base = "https://api." + "telegram.org/bot"
    url = f"{tg_base}{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code != 200:
            print(f"Telegram API Error ({resp.status_code}): {resp.text}")
        return resp.status_code == 200
    except Exception as e:
        print(f"Request error sending to Telegram: {e}")
        return False

def process_public_queue():
    queue = load_queue()
    if not queue:
        return

    now_ts = datetime.now(timezone.utc).timestamp()
    remaining_queue = []

    for post in queue:
        if now_ts - post.get("vip_posted_at", 0) >= 43200:
            public_msg = post["message"] + "\n\n👑 <i>Posted exclusively to VIP members 12 hours ago!</i>"
            if send_to_telegram(PUBLIC_CHANNEL_ID, public_msg):
                print("Delayed post published to Public channel.")
                time.sleep(3)
            else:
                remaining_queue.append(post)
        else:
            remaining_queue.append(post)

    save_queue(remaining_queue)

def run_agent():
    print("1. Checking delayed queue for Public channel...")
    process_public_queue()

    print("2. Scanning for new opportunities in the last 24 hours...")
    items = fetch_recent_posts()
    print(f"Found {len(items)} new posts to evaluate.")

    queue = load_queue()

    for item in items:
        save_seen_url(item["link"])
        result = evaluate_opportunity(item)

        if result.get("is_valid") and result.get("score", 0) >= 6:
            message = (
                f"🔥 <b>New Opportunity ({item['category']})</b>\n"
                f"⭐ <b>AI Trust Score:</b> {result['score']}/10\n\n"
                f"{result['telegram_post']}\n\n"
                f"📍 <b>Source:</b> {item['platform']}\n"
                f"🔗 <a href='{item['link']}'>Click here to view & apply</a>"
            )
            if send_to_telegram(VIP_CHANNEL_ID, message):
                print(f"SUCCESS! Sent opportunity to VIP: {item['title'][:40]}...")
                queue.append({
                    "vip_posted_at": datetime.now(timezone.utc).timestamp(),
                    "message": message
                })
            time.sleep(3)

    save_queue(queue)
    print("Agent run completed successfully.")

if __name__ == "__main__":
    run_agent()
