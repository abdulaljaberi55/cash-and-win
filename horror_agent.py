import os
import time
import json
import random
from datetime import datetime, timezone
import requests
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
    "gemini-2.0-flash",
]

STATE_FILE = "story_state.json"
QUEUE_FILE = "pending_public.json"
RULES_FILE = "rules.txt"

# 14 Days in seconds (14 * 24 * 3600 = 1209600)
TWO_WEEKS_SECONDS = 14 * 24 * 3600

# 2. Bilingual Horror Categories & Settings
HORROR_CATEGORIES = [
    {"en": "Zombies & Apocalypse", "ar": "الزومبي ونهاية العالم", "emoji": "🧟‍♂️"},
    {"en": "Vampires & Cursed Bloodlines", "ar": "مصاصو الدماء والعائلات الملعونة", "emoji": "🧛‍♂️"},
    {"en": "Ghosts & Hauntings", "ar": "الأشباح والأرواح الهائمة", "emoji": "👻"},
    {"en": "Ghouls & Desert/Forest Legends", "ar": "الغيلان وأساطير الصحراء والغابات", "emoji": "👹"},
    {"en": "Creepypasta & Survival Rules", "ar": "قواعد البقاء المرعبة", "emoji": "📜"},
    {"en": "Psychological Horror & Twists", "ar": "الرعب النفسي والنهايات الصادمة", "emoji": "🧠"},
    {"en": "Cursed Objects & Dark Relics", "ar": "الأغراض المسكونة واللعنات القديمة", "emoji": "🕯️"},
    {"en": "Tech Horror & Mysterious Signals", "ar": "الرعب التكنولوجي والرسائل الغامضة", "emoji": "📱"},
]

SETTINGS = [
    "An abandoned hospital on the edge of town / مستشفى مهجور في أطراف المدينة",
    "A midnight train that never stops at stations / قطار ليلي لا يتوقف في المحطات",
    "An isolated village swallowed by fog / قرية معزولة وسط الضباب",
    "An old top-floor apartment / شقة قديمة في الطابق الأخير",
    "A remote desert gas station at 3 AM / محطة وقود نائية على طريق صحراوي",
    "A locked wax museum after midnight / متحف شمع مغلق بعد منتصف الليل",
    "A dense forest with zero phone signal / غابة كثيفة بلا إشارة هاتف",
    "The basement of a newly purchased house / قبو منزل تم شراؤه حديثاً",
]
def load_state():
    if not os.path.exists(STATE_FILE):
        return {"episode": 1, "used_titles": []}
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return {"episode": 1, "used_titles": []}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def load_custom_rules():
    if not os.path.exists(RULES_FILE):
        return "Write in a cinematic, terrifying, and suspenseful style."
    with open(RULES_FILE, "r", encoding="utf-8") as f:
        rules = f.read().strip()
        return rules if rules else "Write in a cinematic, terrifying, and suspenseful style."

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
def generate_bilingual_story(episode_num, used_titles, custom_rules):
    category = random.choice(HORROR_CATEGORIES)
    setting = random.choice(SETTINGS)
    recent_titles = ", ".join(used_titles[-15:]) if used_titles else "None"

    system_instruction = """
    You are a master horror novelist fluent in both cinematic English and literary Arabic.
    Your task is to write a gripping, two-part horror story and provide both an English version and an Arabic version with matching plot details.
    Use ONLY Telegram-supported HTML tags (<b> and <i>) for formatting. Never use <br> or Markdown symbols like ** or #.
    """

    prompt = f"""
    Write a complete two-part horror story for Episode #{episode_num:03d} in BOTH English and Arabic:
    - Category: {category['en']} ({category['ar']})
    - Setting: {setting}
    - Avoid repeating titles or plots similar to: [{recent_titles}]

    Channel Owner's Custom Rules:
    {custom_rules}

    Story Structure & Pacing Rules:
    1. Part 1 (part_1_en & part_1_ar): Builds dread, escalates tension, and stops abruptly at a terrifying cliffhanger (approx. 200-250 words per language).
    2. Part 2 (part_2_en & part_2_ar): Resumes from the exact cliffhanger, reveals the dark truth, and ends with a shocking twist (approx. 200-250 words per language).
    3. Ensure the Arabic version is a natural, literary horror adaptation—not a stiff literal translation.

    Return the output strictly in this JSON format:
    {{
        "title_en": "Catchy English Title",
        "title_ar": "عنوان القصة الجذاب بالعربية",
        "part_1_en": "English Part 1 text formatted in short paragraphs",
        "part_2_en": "English Part 2 text formatted in short paragraphs",
        "part_1_ar": "نص الجزء الأول بالعربية منسقاً بفقرات قصيرة",
        "part_2_ar": "نص الجزء الثاني بالعربية منسقاً بفقرات قصيرة"
    }}
    """

    for attempt in range(1, 4):
        print(f"--- Generation Attempt {attempt}/3 ---")
        for model_name in MODELS_FALLBACK:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        temperature=0.85
                    )
                )
                data = json.loads(response.text)
                data["category"] = category
                data["generated_ok"] = True
                print(f"SUCCESS! Story generated using {model_name} on attempt {attempt}")
                return data
            except Exception as e:
                err_msg = str(e)
                if any(code in err_msg for code in ["503", "UNAVAILABLE", "429", "404", "500"]):
                    print(f"Model {model_name} busy/unavailable, switching to next model...")
                    time.sleep(3)
                    continue
                print(f"Fatal AI error on {model_name}: {e}")
                break

        if attempt < 3:
            wait_time = attempt * 10
            print(f"All models busy. Waiting {wait_time} seconds before retry...")
            time.sleep(wait_time)

    return {"generated_ok": False}

def send_to_telegram(chat_id, text):
    if not chat_id or not TELEGRAM_BOT_TOKEN:
        print("Error: Missing TELEGRAM_BOT_TOKEN or CHAT_ID in Secrets.")
        return False
    tg_api = "api.telegram" + ".org"
    url = f"https://{tg_api}/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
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
def process_delayed_part2():
    queue = load_queue()
    if not queue:
        return

    now_ts = datetime.now(timezone.utc).timestamp()
    remaining_queue = []

    for item in queue:
        if not isinstance(item, dict):
            continue

        if now_ts - item.get("posted_at", 0) >= TWO_WEEKS_SECONDS:
            messages = item.get("public_part2_messages")
            if not messages and "public_part2_msg" in item:
                messages = [item["public_part2_msg"]]

            if not messages or not isinstance(messages, list):
                continue

            all_sent = True
            for msg in messages:
                if not send_to_telegram(PUBLIC_CHANNEL_ID, msg):
                    all_sent = False
                    break
                time.sleep(2)

            if all_sent:
                print(f"SUCCESS! Published delayed bilingual Part 2 for Episode #{item.get('episode')}.")
            else:
                remaining_queue.append(item)
        else:
            remaining_queue.append(item)

    save_queue(remaining_queue)

def run_agent():
    print("1. Checking 14-day delayed queue for Part 2 releases in Public channel...")
    process_delayed_part2()

    state = load_state()
    episode_num = state.get("episode", 1)
    used_titles = state.get("used_titles", [])
    custom_rules = load_custom_rules()

    print(f"2. Generating Bilingual Horror Story Episode #{episode_num:03d}...")
    story = generate_bilingual_story(episode_num, used_titles, custom_rules)

    if story.get("generated_ok"):
        cat = story["category"]

        # --- PUBLIC CHANNEL PART 1 (EN + AR) ---
        pub_p1_en = (
            f"{cat['emoji']} <b>Midnight Tales | File #{episode_num:03d} (Part 1/2)</b>\n"
            f"📌 <b>Category:</b> {cat['en']}\n"
            f"🕯️ <b>{story['title_en']}</b>\n\n"
            f"{story['part_1_en']}\n\n"
            f"⏳ <i>To be continued in Part 2... (Available NOW in our VIP Channel, or here in 2 weeks!)</i>"
        )

        pub_p1_ar = (
            f"{cat['emoji']} <b>حكايات منتصف الليل | ملف #{episode_num:03d} (الجزء 1/2)</b>\n"
            f"📌 <b>التصنيف:</b> {cat['ar']}\n"
            f"🕯️ <b>{story['title_ar']}</b>\n\n"
            f"{story['part_1_ar']}\n\n"
            f"⏳ <i>يتبع في الجزء الثاني... (متاح الآن حصرياً في قناة VIP، ويُنشر هنا بعد أسبوعين!)</i>"
        )

        # --- VIP CHANNEL PART 2 (EN + AR) ---
        vip_p2_en = (
            f"👑 <b>VIP EXCLUSIVE | File #{episode_num:03d} Ending (Part 2/2)</b>\n"
            f"🕯️ <b>{story['title_en']}</b>\n\n"
            f"{story['part_2_en']}\n\n"
            f"🔒 <i>Unlocked exclusively for VIP members 2 weeks before the public release.</i>"
        )

        vip_p2_ar = (
            f"👑 <b>حصري VIP | تكملة ملف #{episode_num:03d} (الجزء 2/2)</b>\n"
            f"🕯️ <b>{story['title_ar']}</b>\n\n"
            f"{story['part_2_ar']}\n\n"
            f"🔒 <i>نُشرت هذه التكملة حصرياً لأعضاء VIP قبل نزولها في القناة العامة بأسبوعين.</i>"
        )

        # --- DELAYED PUBLIC CHANNEL PART 2 (EN + AR) ---
        delayed_p2_en = (
            f"{cat['emoji']} <b>Midnight Tales | File #{episode_num:03d} Ending (Part 2/2)</b>\n"
            f"🕯️ <b>{story['title_en']}</b>\n\n"
            f"{story['part_2_en']}\n\n"
            f"👑 <i>Previously released exclusively to VIP members 2 weeks ago!</i>"
        )

        delayed_p2_ar = (
            f"{cat['emoji']} <b>حكايات منتصف الليل | تكملة ملف #{episode_num:03d} (الجزء 2/2)</b>\n"
            f"🕯️ <b>{story['title_ar']}</b>\n\n"
            f"{story['part_2_ar']}\n\n"
            f"👑 <i>قُدّمت هذه التكملة حصرياً لأعضاء VIP قبل أسبوعين!</i>"
        )

        # Send Public Part 1 (EN then AR)
        s1 = send_to_telegram(PUBLIC_CHANNEL_ID, pub_p1_en)
        time.sleep(2)
        s2 = send_to_telegram(PUBLIC_CHANNEL_ID, pub_p1_ar)
        time.sleep(2)

        # Send VIP Part 2 (EN then AR)
        s3 = send_to_telegram(VIP_CHANNEL_ID, vip_p2_en)
        time.sleep(2)
        s4 = send_to_telegram(VIP_CHANNEL_ID, vip_p2_ar)

        if s1 and s2 and s3 and s4:
            print(f"SUCCESS! Episode #{episode_num:03d} (EN & AR) posted to Public & VIP.")
            queue = load_queue()
            queue.append({
                "episode": episode_num,
                "posted_at": datetime.now(timezone.utc).timestamp(),
                "public_part2_messages": [delayed_p2_en, delayed_p2_ar]
            })
            save_queue(queue)

            state["episode"] = episode_num + 1
            used_titles.append(f"{story['title_en']} / {story['title_ar']}")
            state["used_titles"] = used_titles[-50:]
            save_state(state)
        else:
            print("Warning: One or more messages failed to send.")

    print("Bilingual horror agent run completed.")

if __name__ == "__main__":
    run_agent()
