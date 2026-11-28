"""
Latifa Telegram bot (aiogram 3.x)

Tugmani bossangiz, bot tasodifiy latifa aytadi. Latifalar ro'yxat tugaguncha takrorlanmaydi.
Ma'lumot saqlash kerak emas, shuning uchun baza yo'q.
"""
import asyncio
import html
import logging
import os
import random

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiohttp import web  # aiogram bilan birga o'rnatiladi
from dotenv import load_dotenv

# ---------------------------------------------------------------- Sozlamalar
load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi. .env faylini yarating (.env.example ga qarang).")

BTN_JOKE = "😂 Latifa aytib ber"

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

# ------------------------------------------------------------------ Latifalar
JOKES = [
    "Afandi eshagini qidirib yurib, ketma-ket «Shukr, shukr!» deb ketardi.\n"
    "— Eshaging yo'qolgan-ku, nega shukr qilyapsan? — deb so'rashdi.\n"
    "— Chunki men uning ustida o'tirmagan ekanman. Bo'lmasa men ham yo'qolgan bo'lardim!",

    "Afandidan so'rashdi:\n"
    "— Dunyoning o'rtasi qayerda?\n"
    "Afandi eshagining oyog'i turgan joyni ko'rsatdi:\n"
    "— Mana shu yerda. Ishonmasangiz, o'lchab ko'ring.",

    "Afandi qo'shnisidan qozon qarz olib, qaytarganda ichiga kichkina qozon solib berdi.\n"
    "— Bu nima? — deb hayron bo'ldi qo'shni.\n"
    "— Qozoningiz bola tug'ibdi.\n"
    "Qo'shni xursand bo'ldi. Ertasi kuni Afandi yana qozon so'radi, ammo bu safar qaytarmadi.\n"
    "— Qozoningiz vafot etdi.\n"
    "— Qozon ham o'ladimi?!\n"
    "— Tug'adigan bo'lsa, o'ladi ham-da!",

    "Afandi mehmonga bordi. Mezbon unga sho'rva qo'ydi, ammo go'shti yo'q, faqat suv.\n"
    "— Bu qanday sho'rva? — deb so'radi Afandi.\n"
    "— Bu go'sht qaynagan suvning suvi, — dedi mezbon.\n"
    "— Unda menga suvning suvining suvidan quyib bering, — dedi Afandi, — dasturxonda shu yetishmayapti.",

    "O'qituvchi:\n"
    "— Bolalar, besh o'rikdan ikkitasini yesangiz, nechta qoladi?\n"
    "Sardor o'ylanib turib:\n"
    "— Ustoz, bizda hech qachon o'rik qolmaydi. Hammasini yeb qo'yamiz.",

    "Domla:\n"
    "— Nega darsga kech qoldingiz?\n"
    "Talaba:\n"
    "— Maktab oldida «Sekin yuring» deb yozib qo'yilgan ekan, domla.",

    "Ona o'g'liga:\n"
    "— Telefonni qo'yib, dars qil!\n"
    "— Ona, dars ham telefonda-ku.\n"
    "— Unda nega ekranda multfilm?\n"
    "— Bu... fan bo'yicha qo'shimcha material.",

    "Bemor shifokorga:\n"
    "— Doktor, kuniga o'nta piyola choy ichaman.\n"
    "— Bu ko'p, kamaytiring.\n"
    "Bemor ertasi kuni keldi:\n"
    "— Doktor, tavsiyangizga amal qildim, endi kichikroq piyolalardan ichaman.",

    "Xotin erining oldida kiyimlarini kiyib ko'rib:\n"
    "— Men semirib ketdimmi?\n"
    "Er bir oz o'ylab:\n"
    "— Yo'q, kiyimlar kichrayib ketibdi.\n"
    "Shundan keyin er uch kun oshxonada ovqat yedi.",

    "Chol ko'zoynagini qidirib, butun uyni ag'dardi.\n"
    "— Kampir, ko'zoynagim qani?\n"
    "— Peshonangda-ku!\n"
    "— Rahmat! Hozir uni olib qo'yaman... Faqat bitta muammo bor: endi uni topish uchun yana "
    "ko'zoynak kerak ekan-da.",
]

# Har bir foydalanuvchi uchun "qolgan latifalar" ro'yxati (xotirada saqlanadi).
# Bot qayta ishga tushsa, ro'yxat yangidan aralashtiriladi: bu muammo emas.
_remaining: dict[int, list[int]] = {}
_last_shown: dict[int, int] = {}


def next_joke_index(user_id: int) -> int:
    """Latifalarni aralashtirib beradi: hammasi aytilmaguncha takrorlanmaydi."""
    bag = _remaining.get(user_id)
    if not bag:
        bag = list(range(len(JOKES)))
        random.shuffle(bag)
        # yangi aylanish oldingi aylanishning oxirgi latifasi bilan boshlanmasin
        if len(bag) > 1 and bag[-1] == _last_shown.get(user_id):
            bag[0], bag[-1] = bag[-1], bag[0]
        _remaining[user_id] = bag
    idx = bag.pop()
    _last_shown[user_id] = idx
    return idx


def joke_text(idx: int) -> str:
    return f"😂 <b>Latifa {idx + 1}/{len(JOKES)}</b>\n\n{html.escape(JOKES[idx])}"


# ------------------------------------------------------------------ Tugmalar
def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_JOKE)]],
        resize_keyboard=True,
    )


def more_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔄 Yana latifa", callback_data="more")]]
    )


# ------------------------------------------------------------------ Buyruqlar
@dp.message(CommandStart())
async def cmd_start(m: Message):
    await m.answer(
        f"Salom, <b>{html.escape(m.from_user.full_name)}</b>! 👋\n\n"
        f"Men latifa botman. Pastdagi «{BTN_JOKE}» tugmasini bosing, "
        "sizni kuldirishga harakat qilaman 😄",
        parse_mode="HTML",
        reply_markup=main_keyboard(),
    )


@dp.message(Command("help"))
async def cmd_help(m: Message):
    await m.answer(
        "ℹ️ Latifa uchun «" + BTN_JOKE + "» tugmasini yoki /latifa buyrug'ini bosing.\n"
        f"Menda {len(JOKES)} ta latifa bor, ular aylanib takrorlanadi.",
    )


@dp.message(Command("latifa"))
@dp.message(F.text == BTN_JOKE)
async def send_joke(m: Message):
    idx = next_joke_index(m.from_user.id)
    await m.answer(joke_text(idx), parse_mode="HTML", reply_markup=more_keyboard())


@dp.callback_query(F.data == "more")
async def on_more(call: CallbackQuery):
    idx = next_joke_index(call.from_user.id)
    await call.message.answer(joke_text(idx), parse_mode="HTML", reply_markup=more_keyboard())
    await call.answer()  # bo'lmasa tugma "aylanib" turadi


# Boshqa har qanday xabar (matn, rasm, stiker...)
@dp.message()
async def on_other(m: Message):
    await m.answer(f"Latifa eshitmoqchimisiz? «{BTN_JOKE}» tugmasini bosing 😊", reply_markup=main_keyboard())


# ---------------------------------------------------------- Global xatolar
@dp.errors()
async def on_error(event: ErrorEvent):
    logging.exception("Kutilmagan xato", exc_info=event.exception)
    return True  # bot to'xtab qolmaydi


# ----------------------------------------------------- Render uchun health server
async def start_health_server() -> web.AppRunner | None:
    """Render "web service" portni tinglashni talab qiladi. PORT bo'lmasa (kompyuterda) o'tkazib yuboriladi."""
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
