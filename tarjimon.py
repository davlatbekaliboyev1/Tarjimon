"""
Telegram tarjimon bot (aiogram 3.x)

Rejimlar:
  🌍 Hamma tildan -> O'zbek (til avtomatik aniqlanadi)
  🇬🇧 Ingliz -> O'zbek
  🇺🇿 O'zbek -> Ingliz
  🇷🇺 Rus -> O'zbek
  🇺🇿 O'zbek -> Rus

Statistika SQLite bazasida (bot.db) saqlanadi, bot qayta ishga tushsa ham yo'qolmaydi.
"""
import asyncio
import html
import logging
import os
from contextlib import suppress

import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiohttp import ClientSession, ClientTimeout, web  # aiogram bilan birga o'rnatiladi
from deep_translator import GoogleTranslator
from dotenv import load_dotenv

# ---------------------------------------------------------------- Sozlamalar
load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi. .env faylini yarating (.env.example ga qarang).")

ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)  # umumiy statistikani ko'rish uchun
DB_PATH = os.getenv("DB_PATH", "bot.db")
MAX_CHARS = 3000          # bitta xabardagi eng ko'p belgi
TRANSLATE_TIMEOUT = 20    # soniya
TZ_SHIFT = "+5 hours"     # Toshkent vaqti (UTC+5), statistikadagi "bugun" uchun

# kalit: (tugma matni, manba til, maqsad til)
MODES = {
    "auto_uz": ("🌍 Hamma tildan → 🇺🇿 O'zbek", "auto", "uz"),
    "en_uz": ("🇬🇧 Ingliz → 🇺🇿 O'zbek", "en", "uz"),
    "uz_en": ("🇺🇿 O'zbek → 🇬🇧 Ingliz", "uz", "en"),
    "ru_uz": ("🇷🇺 Rus → 🇺🇿 O'zbek", "ru", "uz"),
    "uz_ru": ("🇺🇿 O'zbek → 🇷🇺 Rus", "uz", "ru"),
}
DEFAULT_MODE = "auto_uz"

BTN_MODE = "🔄 Tilni tanlash"
BTN_MYSTATS = "📊 Mening statistikam"
BTN_HELP = "ℹ️ Yordam"

bot = Bot(BOT_TOKEN)
dp = Dispatcher()


# ------------------------------------------------------------------- Baza
async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id     INTEGER PRIMARY KEY,
                full_name   TEXT,
                username    TEXT,
                mode        TEXT DEFAULT 'auto_uz',
                joined_at   TEXT DEFAULT CURRENT_TIMESTAMP,
                last_active TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS translations (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER,
                mode       TEXT,
                chars      INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_tr_user ON translations(user_id);
            CREATE INDEX IF NOT EXISTS idx_tr_date ON translations(created_at);
            """
        )
        await db.commit()


async def upsert_user(user) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, full_name, username) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                full_name = excluded.full_name,
                username = excluded.username,
                last_active = CURRENT_TIMESTAMP
            """,
            (user.id, user.full_name, user.username),
        )
        await db.commit()


async def get_mode(user_id: int) -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT mode FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
    return row[0] if row and row[0] in MODES else DEFAULT_MODE


async def set_mode(user_id: int, mode: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET mode = ? WHERE user_id = ?", (mode, user_id))
        await db.commit()


async def log_translation(user_id: int, mode: str, chars: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO translations (user_id, mode, chars) VALUES (?, ?, ?)",
            (user_id, mode, chars),
        )
        await db.commit()


async def _one(db, sql: str, params: tuple = ()):
    async with db.execute(sql, params) as cur:
        row = await cur.fetchone()
    return row[0] or 0


async def get_global_stats() -> dict:
    today = f"date('now','{TZ_SHIFT}')"
    async with aiosqlite.connect(DB_PATH) as db:
        s = {
            "users": await _one(db, "SELECT COUNT(*) FROM users"),
            "new_today": await _one(
                db, f"SELECT COUNT(*) FROM users WHERE date(joined_at,'{TZ_SHIFT}') = {today}"
            ),
            "active_today": await _one(
                db, f"SELECT COUNT(*) FROM users WHERE date(last_active,'{TZ_SHIFT}') = {today}"
            ),
            "active_week": await _one(
                db,
                f"SELECT COUNT(*) FROM users "
                f"WHERE date(last_active,'{TZ_SHIFT}') >= date('now','{TZ_SHIFT}','-6 days')",
            ),
            "tr_total": await _one(db, "SELECT COUNT(*) FROM translations"),
            "tr_today": await _one(
                db,
                f"SELECT COUNT(*) FROM translations WHERE date(created_at,'{TZ_SHIFT}') = {today}",
            ),
            "chars_total": await _one(db, "SELECT SUM(chars) FROM translations"),
        }
        async with db.execute(
            "SELECT mode, COUNT(*) FROM translations GROUP BY mode ORDER BY COUNT(*) DESC"
        ) as cur:
            s["by_mode"] = await cur.fetchall()
        async with db.execute(
            "SELECT u.full_name, COUNT(*) c FROM translations t "
            "JOIN users u ON u.user_id = t.user_id "
            "GROUP BY t.user_id ORDER BY c DESC LIMIT 5"
        ) as cur:
            s["top_users"] = await cur.fetchall()
    return s


async def get_user_stats(user_id: int) -> tuple[int, int]:
    async with aiosqlite.connect(DB_PATH) as db:
        count = await _one(db, "SELECT COUNT(*) FROM translations WHERE user_id = ?", (user_id,))
        chars = await _one(db, "SELECT SUM(chars) FROM translations WHERE user_id = ?", (user_id,))
    return count, chars


# ------------------------------------------------------------- Tarjima qismi
async def _translate_gtx(text: str, source: str, target: str) -> str:
    """1-usul: Google'ning gtx manzili (serverlarda odatda bloklanmaydi)."""
    url = "https://translate.googleapis.com/translate_a/single"
    params = {"client": "gtx", "sl": source, "tl": target, "dt": "t"}
    timeout = ClientTimeout(total=TRANSLATE_TIMEOUT)
    async with ClientSession(timeout=timeout) as session:
        async with session.post(url, params=params, data={"q": text}) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
    # javob: [[["tarjima", "asl matn", ...], ...], ...] — bo'laklarni birlashtiramiz
    return "".join(part[0] for part in data[0] if part and part[0])


def _translate_deep_sync(text: str, source: str, target: str) -> str:
    return GoogleTranslator(source=source, target=target).translate(text)


async def _translate_deep(text: str, source: str, target: str) -> str:
    """2-usul (zaxira): deep-translator. U "sinxron" ishlaydi, shuning uchun alohida oqimda
    chaqiramiz, aks holda tarjima paytida bot boshqa foydalanuvchilarga javob bera olmay qoladi."""
    return await asyncio.to_thread(_translate_deep_sync, text, source, target)


async def translate(text: str, source: str, target: str) -> str | None:
    last_error: Exception | None = None
    for name, provider in (("gtx", _translate_gtx), ("deep-translator", _translate_deep)):
        try:
            result = await asyncio.wait_for(provider(text, source, target), timeout=TRANSLATE_TIMEOUT)
            if result and result.strip():
                return result
        except Exception as e:  # keyingi usulga o'tamiz
            last_error = e
            logging.warning("Tarjima usuli '%s' ishlamadi: %s: %s", name, type(e).__name__, e)
    if last_error:
        raise last_error
    return None


# ------------------------------------------------------------------ Tugmalar
def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_MODE)],
            [KeyboardButton(text=BTN_MYSTATS), KeyboardButton(text=BTN_HELP)],
        ],
        resize_keyboard=True,
    )


def modes_keyboard(current: str):
    kb = InlineKeyboardBuilder()
    for key, (label, _, _) in MODES.items():
        mark = "✅ " if key == current else ""
        kb.button(text=f"{mark}{label}", callback_data=f"mode:{key}")
    kb.adjust(1)
    return kb.as_markup()


# ------------------------------------------------------------------ Buyruqlar
@dp.message(CommandStart())
async def cmd_start(m: Message):
    await upsert_user(m.from_user)
    await m.answer(
        f"Salom, <b>{html.escape(m.from_user.full_name)}</b>! 👋\n\n"
        "Men tarjimon botman. Matn yuboring, men uni tarjima qilaman.\n"
        "Avval tarjima yo'nalishini tanlang 👇",
        parse_mode="HTML",
        reply_markup=main_keyboard(),
    )
    await show_modes(m)


@dp.message(Command("help"))
@dp.message(F.text == BTN_HELP)
async def cmd_help(m: Message):
    await m.answer(
        "ℹ️ <b>Yordam</b>\n\n"
        "1. «🔄 Tilni tanlash» tugmasi orqali yo'nalishni tanlang.\n"
        "2. Tarjima qilinadigan matnni yuboring.\n\n"
        "<b>Yo'nalishlar:</b>\n"
        + "\n".join(f"• {label}" for label, _, _ in MODES.values())
        + f"\n\nBitta xabarda eng ko'pi bilan {MAX_CHARS} belgi.\n"
        "Buyruqlar: /mode, /mystats",
        parse_mode="HTML",
    )


@dp.message(Command("mode"))
@dp.message(F.text == BTN_MODE)
async def show_modes(m: Message):
    await upsert_user(m.from_user)
    current = await get_mode(m.from_user.id)
    await m.answer("Tarjima yo'nalishini tanlang:", reply_markup=modes_keyboard(current))


@dp.callback_query(F.data.startswith("mode:"))
async def on_mode(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    if key not in MODES:
        await call.answer("Noma'lum rejim", show_alert=True)
        return
    await upsert_user(call.from_user)
    await set_mode(call.from_user.id, key)
    with suppress(TelegramBadRequest):  # xabar o'zgarmagan bo'lsa Telegram xato beradi
        await call.message.edit_text(
            f"✅ Tanlandi: {MODES[key][0]}\n\nEndi tarjima qilinadigan matnni yuboring.",
            reply_markup=modes_keyboard(key),
        )
    await call.answer("Saqlandi")  # bo'lmasa tugma "aylanib" turadi


@dp.message(Command("mystats"))
@dp.message(F.text == BTN_MYSTATS)
async def my_stats(m: Message):
    count, chars = await get_user_stats(m.from_user.id)
    await m.answer(
        "📊 <b>Sizning statistikangiz</b>\n\n"
        f"Tarjimalar soni: <b>{count}</b>\n"
        f"Tarjima qilingan belgilar: <b>{chars}</b>",
        parse_mode="HTML",
    )


@dp.message(Command("stats"))
async def admin_stats(m: Message):
    if not ADMIN_ID:
        await m.answer("ADMIN_ID .env faylida ko'rsatilmagan.")
        return
    if m.from_user.id != ADMIN_ID:
        return  # begonalarga javob bermaymiz

    s = await get_global_stats()
    by_mode = "\n".join(
        f"  • {MODES[k][0] if k in MODES else k}: <b>{c}</b>" for k, c in s["by_mode"]
    ) or "  hali yo'q"
    top = "\n".join(
        f"  {i}. {html.escape(name or 'Noma`lum')} — <b>{c}</b>"
        for i, (name, c) in enumerate(s["top_users"], 1)
    ) or "  hali yo'q"

    await m.answer(
        "📊 <b>Bot statistikasi</b>\n\n"
        f"👥 Foydalanuvchilar: <b>{s['users']}</b>\n"
        f"🆕 Bugun qo'shilgan: <b>{s['new_today']}</b>\n"
        f"🟢 Bugun faol: <b>{s['active_today']}</b>\n"
        f"📅 7 kunda faol: <b>{s['active_week']}</b>\n\n"
        f"🔤 Jami tarjimalar: <b>{s['tr_total']}</b>\n"
        f"📆 Bugungi tarjimalar: <b>{s['tr_today']}</b>\n"
        f"✍️ Jami belgilar: <b>{s['chars_total']}</b>\n\n"
        f"🌐 <b>Yo'nalishlar bo'yicha:</b>\n{by_mode}\n\n"
        f"🏆 <b>Eng faol 5 foydalanuvchi:</b>\n{top}",
        parse_mode="HTML",
    )


# ------------------------------------------------------- Asosiy: matnni tarjima qilish
@dp.message(F.text)
async def on_text(m: Message):
    text = m.text.strip()
    if not text or text.startswith("/"):
        return
    if len(text) > MAX_CHARS:
        await m.answer(f"⚠️ Matn juda uzun ({len(text)} belgi). {MAX_CHARS} belgidan oshmasin.")
        return

    await upsert_user(m.from_user)
    mode = await get_mode(m.from_user.id)
    _, source, target = MODES[mode]

    await bot.send_chat_action(m.chat.id, "typing")
    try:
        result = await translate(text, source, target)
    except asyncio.TimeoutError:
        await m.answer("⏳ Tarjima uzoq davom etdi. Birozdan keyin qayta urinib ko'ring.")
        return
    except Exception:
        logging.exception("Tarjima xatosi")
        await m.answer("😕 Tarjima qilib bo'lmadi. Birozdan keyin qayta urinib ko'ring.")
        return

    if not result:
        await m.answer("🤔 Bu matnni tarjima qilib bo'lmadi. Boshqa matn yuboring.")
        return

    await m.answer(result)  # parse_mode yo'q: tarjima ichidagi < > belgilari xato bermaydi
    await log_translation(m.from_user.id, mode, len(text))


# Matn bo'lmagan xabarlar (rasm, stiker, ovoz...)
@dp.message()
async def on_other(m: Message):
    await m.answer("📝 Iltimos, tarjima uchun faqat matn yuboring.")


# ---------------------------------------------------------- Global xatolar
@dp.errors()
async def on_error(event: ErrorEvent):
    logging.exception("Kutilmagan xato", exc_info=event.exception)
    return True  # bot to'xtab qolmaydi


async def start_health_server() -> web.AppRunner | None:
    """Render "web service" portni tinglashni talab qiladi. PORT bo'lmasa (kompyuterda) o'tkazib yuboriladi.
    /health manzilini UptimeRobot kabi xizmat bilan ping qilib tursangiz, bepul tarifda bot uxlab qolmaydi."""
    port = os.getenv("PORT")
    if not port:
        return None

    async def health(_request: web.Request) -> web.Response:
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(port)).start()
    logging.info("Health server %s-portda ishlayapti", port)
    return runner


async def main():
    await init_db()
    runner = await start_health_server()
    me = await bot.get_me()
    logging.info("Bot ishga tushdi: @%s", me.username)
    try:
        await dp.start_polling(bot)
    finally:
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
