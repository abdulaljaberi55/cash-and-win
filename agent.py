import os
import time
import json
import urllib.parse
import requests
import feedparser
from datetime import datetime, timezone, timedelta
from google import genai
from google.genai import types

# 1. API Keys & Channel IDs (Loaded from GitHub Secrets)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
VIP_CHANNEL_ID = os.environ.get("VIP_CHANNEL_ID", "")
PUBLIC_CHANNEL_ID = os.environ.get("PUBLIC_CHANNEL_ID", "")

client = genai.Client(api_key=GEMINI_API_KEY)

MODELS_FALLBACK = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash-lite",
]

# 2. Cloud-Friendly Real-Time RSS Sources (Last 24h)
def build_gnews_rss(query):
    encoded = urllib.parse.quote(f"{query} when:1d")
    domain = "news.google" + ".com"
    return f"https://{domain}/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"

SOURCES = [
    {"category": "Paid Gigs & Freelance", "platform": "Global Freelance Radar", "url": build_gnews_rss('"hiring" OR "paid gig" OR "freelance task" remote')},
    {"category": "Paid Gigs & Freelance", "platform": "Remote Work & Tasks", "url": build_gnews_rss('"looking to hire" OR "quick task" payment paypal OR crypto')},
    {"category": "Giveaways & Cash Prizes", "platform": "Global Giveaways", "url": build_gnews_rss('"giveaway" OR "sweepstakes" win cash prize enter')},
    {"category": "Giveaways & Cash Prizes", "platform": "Contests & Rewards", "url": build_gnews_rss('"win a" OR "cash prize" contest free entry')},
    {"category": "Free Trips & Travel Grants", "platform": "Travel Grants & Contests", "url": build_gnews_rss('"win a free trip" OR "all expenses paid trip" OR "travel grant"')},
    {"category": "Free Trips & Travel Grants", "platform": "Funded Volunteering & Youth Programs", "url": build_gnews_rss('"fully funded" conference OR exchange program OR volunteer travel')},
]

SEEN_FILE = "seen_urls.txt"
QUEUE_FILE = "pending_public.json"
RULES_FILE = "rules.txt"

def load_custom_rules():
    if not os.path.exists(RULES_FILE):
        return "No extra custom rules provided. Use standard quality filtering."
    with open(RULES_FILE, "r", encoding="utf-8") as f:
        rules = f.read().strip()
        return rules if rules else "No extra custom rules provided."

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
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    }

    for src in SOURCES:
        try:
            resp = requests.get(src["url"], headers=headers, timeout=15)
            if resp.status_code != 200:
                print(f"Warning: {src['platform']} returned status {resp.status_code}")
                continue
            feed = feedparser.parse(resp.content)
            print(f"Checked {src['platform']}: {len(feed.entries)} entries found.")
            for entry in feed.entries[:8]:
                link = entry.get("link", "").strip()
                if not link or link in seen:
                    continue

                published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
                if published_parsed:
                    pub_dt = datetime.fromtimestamp(time.mktime(published_parsed), tz=timezone.utc)
                    if pub_dt < cutoff:
                        continue

                source_title = entry.get("source", {}).get("title", src["platform"])
                recent_items.append({
                    "category": src["category"],
                    "platform": source_title,
                    "title": entry.get("title", ""),
                    "summary": entry.get("summary", "")[:1000],
                    "link": link
                })
            time.sleep(2)
        except Exception as e:
            print(f"Error fetching {src['platform']}: {e}")

    return recent_items

def evaluate_opportunity(item, custom_rules):
    prompt = f"""
    You are an expert opportunity scout and fraud detector.
    Analyze the following web listing:
    - Category: {item['category']}
    - Source: {item['platform']}
    - Title: {item['title']}
    - Details: {item['summary']}

    STRICT CUSTOM RULES FROM CHANNEL OWNER (MUST FOLLOW):
    {custom_rules}

    Instructions:
    1. Apply the Channel Owner's Custom Rules strictly alongside standard fraud detection.
    2. Rate the legitimacy and value of this opportunity from 1 to 10. Reject anything that violates the rules, asks for upfront fees, or is a closed past event.
    3. If the score is 6 or higher, write a clear, engaging, and well-formatted post in English ready for a Telegram channel. Highlight the reward/prize, eligibility, and how to enter/apply. Use clean bullet points and emojis. Use only <b> or <i> HTML tags if formatting is needed; do not use <br> or unsupported HTML tags.

    Return the output strictly in this JSON format:
    {{
        "score": 8,
        "is_valid": true,
        "telegram_post": "Formatted English post text"
    }}
    """
    for model_name in MODELS_FALLBACK:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2
                )
            )
            data = json.loads(response.text)
            data["evaluated_ok"] = True
            print(f"Evaluated using {model_name} (Score: {data.get('score')})")
            return data
        except Exception as e:
            err_msg = str(e)
            if "503" in err_msg or "UNAVAILABLE" in err_msg or "429" in err_msg:
                print(f"Model {model_name} busy, switching to next model...")
                time.sleep(2)
                continue
            print(f"AI error on {model_name}: {e}")
            break

    return {"score": 0, "is_valid": False, "telegram_post": "", "evaluated_ok": False}

def send_to_telegram(chat_id, text):
    if not chat_id or not TELEGRAM_BOT_TOKEN:
        print("Error: Missing TELEGRAM_BOT_TOKEN or CHAT_ID in Secrets.")
        return False
    tg_domain = "telegram" + ".org"
    url = f"https://api.{tg_domain}/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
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

    custom_rules = load_custom_rules()
    print("2. Loaded custom rules from rules.txt. Scanning for new opportunities...")
    items = fetch_recent_posts()
    print(f"Found {len(items)} new posts to evaluate.")

    queue = load_queue()

    for item in items:
        result = evaluate_opportunity(item, custom_rules)

        if result.get("evaluated_ok"):
            save_seen_url(item["link"])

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
