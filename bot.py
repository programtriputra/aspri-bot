import os
import json
import logging
import threading
import requests
from datetime import datetime
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types
from groq import Groq
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, jsonify
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from asbas import analytics, db as asbas_db, handlers as asbas_handlers

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ── Konfigurasi ──────────────────────────────────────────────────────────────
TELEGRAM_TOKEN  = os.environ.get("TELEGRAM_TOKEN")
GEMINI_API_KEY  = os.environ.get("GEMINI_API_KEY")
GROQ_API_KEY    = os.environ.get("GROQ_API_KEY")
FONNTE_TOKEN    = os.environ.get("FONNTE_TOKEN", "HKxnBuQYNQve3RTv7AHX")
WA_TARGET_DEFAULT = os.environ.get("WA_TARGET_NUMBER", "")
PORT            = int(os.environ.get("PORT", 5000))

GEMINI_MODEL = "gemini-2.0-flash"
GROQ_MODEL   = "llama-3.3-70b-versatile"
SYSTEM_PROMPT = (
    "Kamu adalah asisten AI yang ramah dan membantu. "
    "Jawab pertanyaan dengan jelas, informatif, dan dalam bahasa yang sama dengan user. "
    "Jika user berbicara Bahasa Indonesia, balas dalam Bahasa Indonesia. "
    "Jika user berbicara Bahasa Inggris, balas dalam Bahasa Inggris."
)
JAKARTA_TZ = ZoneInfo("Asia/Jakarta")
CONFIG_FILE = "config.json"

for key, name in [(TELEGRAM_TOKEN, "TELEGRAM_TOKEN"), (GEMINI_API_KEY, "GEMINI_API_KEY")]:
    if not key:
        raise ValueError(f"{name} tidak ditemukan di environment variables")

gemini_client = genai.Client(api_key=GEMINI_API_KEY)
groq_client   = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None

# ── Percakapan & state ────────────────────────────────────────────────────────
conversation_histories: dict[int, list[dict]] = {}
active_provider: dict[int, str] = {}
MAX_HISTORY = 20
START_TIME  = datetime.now(JAKARTA_TZ)


# ── Persistensi nomor WA ──────────────────────────────────────────────────────
def load_config() -> dict:
    try:
        with open(CONFIG_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(data: dict) -> None:
    try:
        current = load_config()
        current.update(data)
        with open(CONFIG_FILE, "w") as f:
            json.dump(current, f, indent=2)
    except Exception as e:
        logger.error(f"Gagal menyimpan config: {e}")


def get_wa_target() -> str:
    return load_config().get("wa_target", WA_TARGET_DEFAULT)


def set_wa_target(number: str) -> None:
    save_config({"wa_target": number})
    logger.info(f"Nomor WA target diupdate: {number}")


# ── AI helpers ────────────────────────────────────────────────────────────────
def call_gemini_simple(prompt: str) -> str:
    response = gemini_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(max_output_tokens=300),
    )
    return response.text.strip()


def call_groq_simple(prompt: str) -> str:
    if not groq_client:
        raise RuntimeError("GROQ_API_KEY tidak dikonfigurasi")
    response = groq_client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=300,
    )
    return response.choices[0].message.content.strip()


def generate_romantic_message() -> str:
    today = datetime.now(JAKARTA_TZ)
    today_str = today.strftime("%A, %d %B %Y")
    day_of_year = today.timetuple().tm_yday

    tipe_pesan = (day_of_year % 5) + 1

    instruksi = {
        1: (
            "Ucapan selamat pagi yang hangat dan penuh perhatian. "
            "Terasa seperti pelukan pagi — tulus, lembut, dan membuat orang merasa diperhatikan. "
            "Boleh menyebut hal-hal kecil yang menyenangkan di pagi hari seperti kopi, sinar matahari, atau udara segar."
        ),
        2: (
            "Pesan motivasi pagi yang menyemangati dan membangkitkan semangat. "
            "Bukan klise seperti 'semangat ya!' tapi kata-kata yang benar-benar terasa mendorong dan bermakna. "
            "Boleh sedikit puitis tapi tetap terasa membumi dan nyata."
        ),
        3: (
            "Pesan lucu dan menggemaskan untuk pagi hari. "
            "Ringan, bikin senyum, mungkin sedikit gemas atau playful. "
            "Bisa berupa analogi konyol, perbandingan lucu, atau ungkapan sayang yang menggemaskan. "
            "Tetap sopan dan manis, bukan kasar."
        ),
        4: (
            "Pesan romantis yang puitis dan mendalam. "
            "Gunakan metafora alam, waktu, atau perasaan. "
            "Terasa tulus, menyentuh hati, dan berbeda dari ungkapan klise biasa."
        ),
        5: (
            "Menanyakan kabar dengan cara yang manis dan peduli. "
            "Bukan sekadar 'gimana kabarmu?' tapi diungkapkan dengan cara yang hangat, perhatian, dan membuat orang merasa benar-benar dihargai. "
            "Boleh disertai satu kalimat penyemangat kecil."
        ),
    }

    prompt = (
        f"Hari ini adalah {today_str}. "
        f"Buatkan SATU pesan pagi dalam Bahasa Indonesia dengan gaya berikut: {instruksi[tipe_pesan]} "
        "Pesan HARUS diawali dengan sapaan 'Selamat pagi sayang' atau variasi manisnya "
        "(misalnya: 'Selamat pagi, sayang', 'Hai sayang, selamat pagi', dll). "
        "Tulis HANYA pesannya saja — tanpa awalan seperti 'Berikut pesannya:', tanpa tanda kutip, tanpa penjelasan. "
        "Pesan harus natural, tidak lebay, dan terasa seperti ditulis oleh manusia yang benar-benar peduli. "
        "Panjang 1-3 kalimat."
    )

    tipe_nama = {1: "Selamat Pagi", 2: "Motivasi", 3: "Lucu/Gemas", 4: "Romantis Puitis", 5: "Tanya Kabar"}
    logger.info(f"Generate pesan pagi tipe {tipe_pesan}: {tipe_nama[tipe_pesan]}")

    try:
        msg = call_gemini_simple(prompt)
        logger.info(f"Pesan pagi digenerate via Gemini (tipe: {tipe_nama[tipe_pesan]})")
        return msg
    except Exception as e:
        logger.warning(f"Gemini gagal generate pesan pagi: {e}")

    if groq_client:
        try:
            msg = call_groq_simple(prompt)
            logger.info(f"Pesan pagi digenerate via Groq (tipe: {tipe_nama[tipe_pesan]})")
            return msg
        except Exception as e:
            logger.error(f"Groq juga gagal: {e}")

    fallback = {
        1: "Selamat pagi sayang! Semoga harimu dimulai dengan secangkir kebahagiaan dan senyuman yang tulus. ☀️",
        2: "Selamat pagi sayang! Pagi ini adalah halaman baru yang belum tertulis — isi dengan hal-hal yang membuatmu bangga. Semangat!",
        3: "Hai sayang, selamat pagi! Dunia sudah menunggu dan kamu terlalu menggemaskan untuk dilewatkan. 🐣",
        4: "Selamat pagi sayang. Seperti embun yang tak pernah lelah menyapa dedaunan, rinduku padamu selalu hadir di setiap pagi.",
        5: "Selamat pagi sayang, sudah bangun? Semoga semalam tidurnya nyenyak dan hari ini kamu baik-baik saja ya. 💛",
    }
    return fallback[tipe_pesan]


def call_gemini_chat(user_id: int, user_message: str) -> str:
    history_gemini = [
        types.Content(
            role="model" if m["role"] == "assistant" else m["role"],
            parts=[types.Part(text=m["content"])]
        )
        for m in get_history(user_id)
    ]
    chat = gemini_client.chats.create(
        model=GEMINI_MODEL,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            max_output_tokens=1024,
        ),
        history=history_gemini,
    )
    return chat.send_message(user_message).text


def call_groq_chat(user_id: int, user_message: str) -> str:
    if not groq_client:
        raise RuntimeError("GROQ_API_KEY tidak dikonfigurasi")
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in get_history(user_id):
        messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": user_message})
    response = groq_client.chat.completions.create(
        model=GROQ_MODEL,
        messages=messages,
        max_tokens=1024,
    )
    return response.choices[0].message.content


# ── Fonnte WhatsApp API ───────────────────────────────────────────────────────
def send_whatsapp(target: str, message: str) -> dict:
    try:
        response = requests.post(
            "https://api.fonnte.com/send",
            headers={"Authorization": FONNTE_TOKEN},
            data={"target": target, "message": message},
            timeout=15,
        )
        result = response.json()
        logger.info(f"Fonnte response ke {target}: {result}")
        return result
    except Exception as e:
        logger.error(f"Gagal kirim WhatsApp ke {target}: {e}")
        return {"status": False, "error": str(e)}


def daily_love_job() -> None:
    target = get_wa_target()
    if not target:
        logger.warning("Nomor WA target belum dikonfigurasi, lewati pengiriman")
        return

    now = datetime.now(JAKARTA_TZ).strftime("%H:%M WIB, %d %B %Y")
    logger.info(f"Menjalankan daily love job pukul {now} → {target}")

    message = generate_romantic_message()
    result  = send_whatsapp(target, message)

    status = "✅ Berhasil" if result.get("status") else f"❌ Gagal: {result.get('reason', result)}"
    logger.info(f"Daily love job selesai — {status}")


# ── Conversation helpers ──────────────────────────────────────────────────────
def get_history(user_id: int) -> list[dict]:
    return conversation_histories.get(user_id, [])


def add_to_history(user_id: int, role: str, content: str) -> None:
    if user_id not in conversation_histories:
        conversation_histories[user_id] = []
    conversation_histories[user_id].append({"role": role, "content": content})
    if len(conversation_histories[user_id]) > MAX_HISTORY * 2:
        conversation_histories[user_id] = conversation_histories[user_id][-(MAX_HISTORY * 2):]


def clear_history(user_id: int) -> None:
    conversation_histories.pop(user_id, None)
    active_provider.pop(user_id, None)


# ── Flask web server ──────────────────────────────────────────────────────────
flask_app = Flask(__name__)


@flask_app.route("/")
def index():
    uptime = datetime.now(JAKARTA_TZ) - START_TIME
    h, rem  = divmod(int(uptime.total_seconds()), 3600)
    m, s    = divmod(rem, 60)
    wa_target = get_wa_target()
    try:
        asbas_snapshot = {
            "revenue_30d": analytics.revenue_summary(30),
            "funnel":      analytics.funnel_counts(),
        }
    except Exception as e:
        asbas_snapshot = {"error": str(e)}
    return jsonify({
        "status": "ok",
        "message": "Telegram bot is running",
        "primary_model": GEMINI_MODEL,
        "backup_model": GROQ_MODEL,
        "uptime": f"{h}h {m}m {s}s",
        "active_users": len(conversation_histories),
        "using_gemini": sum(1 for p in active_provider.values() if p == "gemini"),
        "using_groq": sum(1 for p in active_provider.values() if p == "groq"),
        "wa_target": wa_target or "belum dikonfigurasi",
        "daily_love_schedule": "06:00 WIB",
        "asbas": asbas_snapshot,
    })


@flask_app.route("/ping")
def ping():
    return jsonify({"status": "pong", "timestamp": datetime.now(JAKARTA_TZ).isoformat()})


@flask_app.route("/health")
def health():
    return jsonify({"status": "healthy"}), 200


@flask_app.route("/schedule")
def schedule_status():
    now = datetime.now(JAKARTA_TZ)
    job = scheduler.get_job("daily_love")
    next_run = None
    countdown_sec = None
    if job and job.next_run_time:
        next_run_dt = job.next_run_time.astimezone(JAKARTA_TZ)
        next_run = next_run_dt.isoformat()
        countdown_sec = int((next_run_dt - now).total_seconds())
    tipe_nama = {1: "Selamat Pagi Hangat", 2: "Motivasi", 3: "Lucu & Gemas",
                 4: "Romantis Puitis", 5: "Tanya Kabar"}
    besok_yday = now.replace(hour=6, minute=0).timetuple().tm_yday
    tipe_besok = (besok_yday % 5) + 1
    return jsonify({
        "scheduler_running": scheduler.running,
        "job_id": "daily_love",
        "schedule": "06:00 WIB setiap hari",
        "next_run_wib": next_run,
        "countdown_seconds": countdown_sec,
        "wa_target": get_wa_target() or "belum dikonfigurasi",
        "tipe_pesan_besok": tipe_nama[tipe_besok],
        "waktu_sekarang_wib": now.isoformat(),
    })


@flask_app.route("/send-love-now")
def send_love_now():
    target = get_wa_target()
    if not target:
        return jsonify({"status": False, "error": "Nomor WA belum dikonfigurasi"}), 400
    message = generate_romantic_message()
    result = send_whatsapp(target, message)
    return jsonify({"status": result.get("status"), "message": message, "result": result})


def run_flask():
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    flask_app.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False)


# ── Telegram command handlers ─────────────────────────────────────────────────
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    name = user.first_name or "Pengguna"
    backup = f" + Groq ({GROQ_MODEL})" if groq_client else ""
    await update.message.reply_text(
        f"Halo, {name}! 👋\n\n"
        f"Saya bot AI dengan {GEMINI_MODEL}{backup}.\n\n"
        "Perintah yang tersedia:\n"
        "• /start — Pesan selamat datang\n"
        "• /help — Panduan lengkap\n"
        "• /clear — Hapus riwayat percakapan\n"
        "• /setwa [nomor] — Set nomor WA untuk pesan romantis harian\n\n"
        "Ketik pesan apa saja untuk mulai ngobrol!"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    wa_target = get_wa_target() or "belum diset"
    await update.message.reply_text(
        "🤖 *Panduan Penggunaan Bot*\n\n"
        "*Model AI:*\n"
        f"• Utama: {GEMINI_MODEL} (Google Gemini)\n"
        f"• Backup: {GROQ_MODEL} (Groq)\n\n"
        "*Perintah:*\n"
        "• /start — Pesan selamat datang\n"
        "• /help — Tampilkan panduan ini\n"
        "• /clear — Hapus riwayat percakapan\n"
        "• /setwa [nomor] — Set nomor WA tujuan pesan romantis\n"
        "  Contoh: `/setwa 6281770921422`\n\n"
        "💌 *Pesan Romantis Harian:*\n"
        f"• Jadwal: setiap hari pukul 06.00 WIB\n"
        f"• Nomor tujuan saat ini: `{wa_target}`\n"
        "• AI generate kalimat puitis unik setiap hari\n"
        "• Dikirim via WhatsApp (Fonnte API)\n\n"
        "🧠 *ASBAS — Sales & Business Automation:*\n"
        "• /catalog — lihat katalog produk/jasa\n"
        "• /addproduct <harga> <nama> — tambah produk\n"
        "• /customers — daftar customer terbaru\n"
        "• /tag <id> <label> — ubah tag customer\n"
        "• /invoice <cid> <jumlah> <nama> — buat invoice\n"
        "• /paid <order_id> — tandai lunas\n"
        "• /tasks, /done <id> — manajemen tugas\n"
        "• /analytics — ringkasan bisnis 30 hari\n"
        "• /broadcast <tag> <pesan> — kirim ke segmen\n\n"
        "*Tips:*\n"
        "• Bisa bertanya dalam Bahasa Indonesia atau Inggris\n"
        "• Jika Gemini gagal, bot otomatis pakai Groq",
        parse_mode="Markdown",
    )


async def mylove_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        current = get_wa_target() or "belum diset"
        await update.message.reply_text(
            "💌 *Set Nomor WhatsApp untuk Pesan Romantis Harian*\n\n"
            f"Nomor saat ini: `{current}`\n\n"
            "Gunakan format:\n"
            "`/setwa 6281770921422`\n\n"
            "Pastikan nomor diawali kode negara (62 untuk Indonesia).",
            parse_mode="Markdown",
        )
        return

    number = context.args[0].strip().replace("+", "").replace("-", "").replace(" ", "")

    if not number.isdigit() or len(number) < 10:
        await update.message.reply_text(
            "❌ Format nomor tidak valid.\n"
            "Contoh yang benar: `/setwa 6281770921422`",
            parse_mode="Markdown",
        )
        return

    set_wa_target(number)
    await update.message.reply_text(
        f"✅ Nomor WhatsApp berhasil disimpan!\n\n"
        f"📱 Tujuan: `{number}`\n"
        f"⏰ Jadwal: Setiap hari pukul 06.00 WIB\n\n"
        "Pesan romantis puitis akan dikirim otomatis setiap pagi 💕",
        parse_mode="Markdown",
    )
    logger.info(f"Nomor WA diupdate oleh user {update.effective_user.id}: {number}")


async def clear_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    clear_history(update.effective_user.id)
    await update.message.reply_text(
        "🗑️ Riwayat percakapan telah dihapus.\n"
        "Kamu bisa memulai percakapan baru sekarang!"
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    user_message = update.message.text

    if not user_message or not user_message.strip():
        return

    await update.message.chat.send_action("typing")

    reply = None
    provider_used = None

    try:
        reply = call_gemini_chat(user_id, user_message)
        provider_used = "gemini"
    except Exception as e:
        logger.warning(f"User {user_id}: Gemini gagal ({e}), mencoba Groq...")
        if groq_client:
            try:
                reply = call_groq_chat(user_id, user_message)
                provider_used = "groq"
            except Exception as e2:
                logger.error(f"User {user_id}: Groq juga gagal — {e2}")

    if reply:
        add_to_history(user_id, "user", user_message)
        add_to_history(user_id, "assistant", reply)
        active_provider[user_id] = provider_used

        for i in range(0, len(reply), 4096):
            await update.message.reply_text(reply[i:i + 4096])
    else:
        await update.message.reply_text(
            "⚠️ Maaf, semua layanan AI sedang tidak tersedia. "
            "Silakan coba lagi beberapa saat."
        )


async def jadwal_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    now = datetime.now(JAKARTA_TZ)
    wa_target = get_wa_target() or "belum diset"

    job = scheduler.get_job("daily_love")
    if job and job.next_run_time:
        next_run = job.next_run_time.astimezone(JAKARTA_TZ)
        selisih = next_run - now
        total_menit = int(selisih.total_seconds() // 60)
        jam_lagi = total_menit // 60
        menit_lagi = total_menit % 60
        waktu_berikut = next_run.strftime("%H:%M WIB, %d %B %Y")
        countdown = f"{jam_lagi} jam {menit_lagi} menit lagi"
    else:
        waktu_berikut = "tidak diketahui"
        countdown = "-"

    tipe_nama = {1: "☀️ Selamat Pagi Hangat", 2: "💪 Motivasi", 3: "😄 Lucu & Gemas",
                 4: "💕 Romantis Puitis", 5: "🥰 Tanya Kabar"}
    besok = datetime.now(JAKARTA_TZ).replace(hour=6, minute=0)
    tipe_besok = (besok.timetuple().tm_yday % 5) + 1

    await update.message.reply_text(
        "🗓 *Status Jadwal Pesan Pagi*\n\n"
        f"⏰ Jadwal kirim: setiap hari pukul *06.00 WIB*\n"
        f"📅 Pengiriman berikutnya: `{waktu_berikut}`\n"
        f"⏳ Hitung mundur: `{countdown}`\n"
        f"📱 Nomor tujuan: `{wa_target}`\n"
        f"💬 Tipe pesan besok: {tipe_nama[tipe_besok]}\n\n"
        f"🕐 Waktu sekarang: `{now.strftime('%H:%M WIB, %d %B %Y')}`\n\n"
        "Gunakan /setwa untuk ganti nomor tujuan.",
        parse_mode="Markdown",
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error(f"Exception saat menangani update: {context.error}")


# ── Scheduler (global agar bisa diakses dari command handler & Flask) ─────────
scheduler = BackgroundScheduler(timezone=JAKARTA_TZ)


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    # Flask web server
    threading.Thread(target=run_flask, daemon=True).start()
    logger.info(f"Web server berjalan di port {PORT}")

    # APScheduler — kirim pesan pagi setiap hari 06:00 WIB
    scheduler.add_job(
        daily_love_job,
        CronTrigger(hour=6, minute=0, timezone=JAKARTA_TZ),
        id="daily_love",
        name="Daily Morning WhatsApp",
        replace_existing=True,
    )
    scheduler.start()
    wa_target = get_wa_target() or "belum dikonfigurasi"
    logger.info(f"Scheduler aktif — daily love job 06:00 WIB → {wa_target}")

    # Telegram bot
    providers = f"Gemini ({GEMINI_MODEL})"
    if groq_client:
        providers += f" + Groq backup ({GROQ_MODEL})"
    logger.info(f"Memulai bot Telegram dengan: {providers}")

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start",  start_command))
    app.add_handler(CommandHandler("help",   help_command))
    app.add_handler(CommandHandler("clear",  clear_command))
    app.add_handler(CommandHandler("setwa", mylove_command))

    # ── ASBAS commands (AI Sales & Business Automation System) ────────────
    asbas_db.init_db()
    app.add_handler(CommandHandler("addproduct", asbas_handlers.cmd_add_product))
    app.add_handler(CommandHandler("catalog",    asbas_handlers.cmd_catalog))
    app.add_handler(CommandHandler("customers",  asbas_handlers.cmd_customers))
    app.add_handler(CommandHandler("tag",        asbas_handlers.cmd_tag))
    app.add_handler(CommandHandler("invoice",    asbas_handlers.cmd_invoice))
    app.add_handler(CommandHandler("paid",       asbas_handlers.cmd_mark_paid))
    app.add_handler(CommandHandler("tasks",      asbas_handlers.cmd_tasks))
    app.add_handler(CommandHandler("done",       asbas_handlers.cmd_task_done))
    app.add_handler(CommandHandler("analytics",  asbas_handlers.cmd_analytics))
    app.add_handler(
        CommandHandler("broadcast", asbas_handlers.make_broadcast_handler(send_whatsapp))
    )
    logger.info("ASBAS handlers terdaftar")

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_error_handler(error_handler)

    logger.info("Bot berjalan! Tekan Ctrl+C untuk berhenti.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
