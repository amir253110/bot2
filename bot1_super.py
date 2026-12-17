"""
🤖 SuperBot — 8 ta vazifali Telegram bot (aiogram 3.x)

Bo'limlar:
  1. 🌤 Ob-havo        (Open-Meteo, API kalit kerak emas)
  2. 💱 Valyuta        (O'zbekiston Markaziy banki kurslari + konvertatsiya)
  3. 🎮 O'yinlar       (animatsiyali dice: 🎲 🎯 🏀 ⚽ 🎳 🎰)
  4. 🔐 Parol          (xavfsiz generator + "scramble" animatsiyasi)
  5. 📷 QR kod         (matn/havola -> QR rasm)
  6. 🧮 Kalkulyator    (inline tugmalar + matn orqali, xavfsiz hisoblash)
  7. ⏰ Eslatma        (belgilangan vaqtdan keyin xabar yuboradi)
  8. 🧠 Viktorina      (ball hisoblanadigan savol-javob)

Ishga tushirish:
  pip install -r requirements.txt
  BOT_TOKEN=9215659994:AAH5EW1IkGLTj4iMn98FtNIH8gMG2OlVdtw        (yoki .env faylga BOT_TOKEN=... yozing)
"""

from __future__ import annotations

import ast
import asyncio
import io
import logging
import math
import operator
import os
import random
import re
import secrets
import string
import time
from datetime import datetime
from html import escape
from typing import Any, Awaitable, TypeVar

import aiohttp
import qrcode
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    CallbackQuery,
    ErrorEvent,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

try:  # ixtiyoriy: .env faylni o'qish
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
log = logging.getLogger("superbot")

router = Router()
T = TypeVar("T")

# ════════════════════════════════════════════════════════════════════
#  🎨  DIZAYN VA ANIMATSIYA YORDAMCHILARI
# ════════════════════════════════════════════════════════════════════

BTN_WEATHER = "🌤 Ob-havo"
BTN_CURRENCY = "💱 Valyuta"
BTN_GAMES = "🎮 O'yinlar"
BTN_PASSWORD = "🔐 Parol"
BTN_QR = "📷 QR kod"
BTN_CALC = "🧮 Kalkulyator"
BTN_REMIND = "⏰ Eslatma"
BTN_QUIZ = "🧠 Viktorina"

MENU_BUTTONS = {
    BTN_WEATHER, BTN_CURRENCY, BTN_GAMES, BTN_PASSWORD,
    BTN_QR, BTN_CALC, BTN_REMIND, BTN_QUIZ,
}

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BG_TASKS: set[asyncio.Task] = set()  # fon vazifalari "yig'ib yuborilmasligi" uchun


def main_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_WEATHER), KeyboardButton(text=BTN_CURRENCY)],
        [KeyboardButton(text=BTN_GAMES), KeyboardButton(text=BTN_PASSWORD)],
        [KeyboardButton(text=BTN_QR), KeyboardButton(text=BTN_CALC)],
        [KeyboardButton(text=BTN_REMIND), KeyboardButton(text=BTN_QUIZ)],
    ]
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        input_field_placeholder="Bo'limni tanlang 👇",
    )


def progress_bar(percent: int, width: int = 10) -> str:
    percent = max(0, min(100, percent))
    filled = round(width * percent / 100)
    return "▰" * filled + "▱" * (width - filled) + f" {percent}%"


async def safe_edit(msg: Message, text: str, markup: Any = None) -> None:
    """Xabarni tahrirlaydi; 'o'zgarmagan' yoki flood xatolarini e'tiborsiz qoldiradi."""
    try:
        await msg.edit_text(text, reply_markup=markup)
    except (TelegramBadRequest, TelegramRetryAfter):
        pass


async def with_loading(msg: Message, title: str, coro: Awaitable[T], min_time: float = 1.4) -> T:
    """Vazifa bajarilguncha spinner + progress animatsiyasini ko'rsatadi."""
    loop = asyncio.get_running_loop()
    task = asyncio.ensure_future(coro)
    started = loop.time()
    i = 0
    try:
        while not task.done() or loop.time() - started < min_time:
            frame = SPINNER[i % len(SPINNER)]
            bar = progress_bar((i * 14) % 100)
            await safe_edit(msg, f"{frame} <b>{title}</b>\n<code>{bar}</code>")
            i += 1
            await asyncio.sleep(0.7)
    except asyncio.CancelledError:
        task.cancel()
        raise
    return await task


def spawn(coro: Awaitable[Any]) -> None:
    task = asyncio.ensure_future(coro)
    BG_TASKS.add(task)
    task.add_done_callback(BG_TASKS.discard)


def fmt_num(x: float, digits: int = 2) -> str:
    return f"{x:,.{digits}f}".replace(",", " ")


# ════════════════════════════════════════════════════════════════════
#  🚀  /start, /help, /cancel
# ════════════════════════════════════════════════════════════════════

HELP_TEXT = (
    "📚 <b>Imkoniyatlar</b>\n\n"
    "🌤 <b>Ob-havo</b> — istalgan shahar uchun 3 kunlik prognoz\n"
    "💱 <b>Valyuta</b> — Markaziy bank kurslari va konvertatsiya\n"
    "🎮 <b>O'yinlar</b> — 🎲 🎯 🏀 ⚽ 🎳 🎰\n"
    "🔐 <b>Parol</b> — kuchli parol generatori\n"
    "📷 <b>QR kod</b> — matn yoki havoladan QR rasm\n"
    "🧮 <b>Kalkulyator</b> — tugmalar yoki matn orqali\n"
    "⏰ <b>Eslatma</b> — kerakli vaqtda eslatib qo'yaman\n"
    "🧠 <b>Viktorina</b> — bilimingizni sinab ko'ring\n\n"
    "Bekor qilish: /cancel"
)


@router.message(CommandStart())
async def cmd_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    name = escape(m.from_user.first_name) if m.from_user else "do'stim"
    msg = await m.answer("🤖 <b>Bot ishga tushmoqda...</b>")
    for p in (0, 25, 50, 75, 100):
        await safe_edit(msg, f"🤖 <b>Bot ishga tushmoqda...</b>\n<code>{progress_bar(p)}</code>")
        await asyncio.sleep(0.45)
    await safe_edit(
        msg,
        f"✨ <b>Salom, {name}!</b> ✨\n\n"
        "Men <b>SuperBot</b>man — 8 ta foydali vazifani bajaraman.\n"
        "Pastdagi menyudan kerakli bo'limni tanlang 👇",
    )
    await m.answer("🏠 <b>Asosiy menyu</b>", reply_markup=main_kb())


@router.message(Command("help"))
async def cmd_help(m: Message) -> None:
    await m.answer(HELP_TEXT, reply_markup=main_kb())


@router.message(Command("menu"))
async def cmd_menu(m: Message, state: FSMContext) -> None:
    await state.clear()
    await m.answer("🏠 <b>Asosiy menyu</b>", reply_markup=main_kb())


@router.message(Command("cancel"))
async def cmd_cancel(m: Message, state: FSMContext) -> None:
    await state.clear()
    await m.answer("✅ Bekor qilindi.", reply_markup=main_kb())


# ════════════════════════════════════════════════════════════════════
#  🌤  1. OB-HAVO
# ════════════════════════════════════════════════════════════════════

class WeatherState(StatesGroup):
    city = State()


CITY_ALIASES = {
    "toshkent": "Tashkent", "samarqand": "Samarkand", "buxoro": "Bukhara",
    "namangan": "Namangan", "andijon": "Andijan", "farg'ona": "Fergana",
    "fargona": "Fergana", "xiva": "Khiva", "nukus": "Nukus", "qarshi": "Karshi",
    "urganch": "Urgench", "termiz": "Termez", "navoiy": "Navoiy",
    "jizzax": "Jizzakh", "guliston": "Gulistan", "moskva": "Moscow",
    "london": "London", "istanbul": "Istanbul", "dubay": "Dubai",
}
UZ_WEEKDAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]


def describe_weather(code: int) -> tuple[str, str]:
    if code == 0:
        return "☀️", "Ochiq osmon"
    if code in (1, 2):
        return "🌤", "Asosan ochiq"
    if code == 3:
        return "☁️", "Bulutli"
    if code in (45, 48):
        return "🌫", "Tuman"
    if 51 <= code <= 57:
        return "🌦", "Mayda yomg'ir"
    if 61 <= code <= 67:
        return "🌧", "Yomg'ir"
    if 71 <= code <= 77:
        return "❄️", "Qor"
    if 80 <= code <= 82:
        return "🌧", "Jala"
    if code in (85, 86):
        return "🌨", "Qor yog'ishi"
    if code >= 95:
        return "⛈", "Momaqaldiroq"
    return "🌡", "Noma'lum"


async def fetch_weather(city: str) -> dict | None:
    query = CITY_ALIASES.get(city.strip().lower(), city.strip())
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": query, "count": 1, "language": "en"},
        ) as r:
            r.raise_for_status()
            geo = await r.json()
        results = geo.get("results")
        if not results:
            return None
        place = results[0]
        async with session.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min",
                "timezone": "auto",
                "forecast_days": 3,
            },
        ) as r:
            r.raise_for_status()
            forecast = await r.json()
    return {"place": place, "forecast": forecast}


def weather_text(data: dict) -> str:
    place, fc = data["place"], data["forecast"]
    cur, daily = fc["current"], fc["daily"]
    emoji, desc = describe_weather(int(cur["weather_code"]))
    name = escape(place.get("name", "?"))
    country = escape(place.get("country", ""))
    lines = [
        f"{emoji} <b>{name}</b>, {country}",
        f"<i>{desc}</i>",
        "",
        f"🌡 Harorat: <b>{cur['temperature_2m']:.0f}°C</b> (his etiladi: {cur['apparent_temperature']:.0f}°C)",
        f"💧 Namlik: <b>{cur['relative_humidity_2m']}%</b>",
        f"💨 Shamol: <b>{cur['wind_speed_10m']:.0f} km/soat</b>",
        "",
        "📅 <b>3 kunlik prognoz</b>",
    ]
    for i, day in enumerate(daily["time"]):
        dt = datetime.strptime(day, "%Y-%m-%d")
        e, _ = describe_weather(int(daily["weather_code"][i]))
        lines.append(
            f"{e} <b>{UZ_WEEKDAYS[dt.weekday()]}</b> {dt:%d.%m}: "
            f"{daily['temperature_2m_min'][i]:.0f}° … {daily['temperature_2m_max'][i]:.0f}°C"
        )
    return "\n".join(lines)


def cities_kb():
    b = InlineKeyboardBuilder()
    for c in ("Toshkent", "Samarqand", "Buxoro", "Namangan", "Andijon", "Xiva"):
        b.button(text=f"📍 {c}", callback_data=f"w:{c}")
    b.adjust(3)
    return b.as_markup()


async def send_weather(target: Message, city: str) -> None:
    msg = await target.answer("⠋ <b>Ob-havo yuklanmoqda</b>")
    try:
        data = await with_loading(msg, "Ob-havo yuklanmoqda", fetch_weather(city))
    except Exception:
        log.exception("Ob-havo xatosi")
        await safe_edit(msg, "⚠️ Ob-havo xizmatiga ulanib bo'lmadi. Keyinroq urinib ko'ring.")
        return
    if data is None:
        await safe_edit(msg, f"🔎 «{escape(city)}» topilmadi. Boshqa nom bilan urinib ko'ring.")
        return
    await safe_edit(msg, weather_text(data), cities_kb())


@router.message(F.text == BTN_WEATHER)
async def weather_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(WeatherState.city)
    await m.answer(
        "🌍 <b>Ob-havo</b>\n\nShahar nomini yozing yoki tugmadan tanlang:",
        reply_markup=cities_kb(),
    )


@router.callback_query(F.data.startswith("w:"))
async def weather_cb(call: CallbackQuery) -> None:
    await call.answer()
    if isinstance(call.message, Message) and call.data:
        await send_weather(call.message, call.data.split(":", 1)[1])


@router.message(WeatherState.city, F.text)
async def weather_city(m: Message) -> None:
    await send_weather(m, m.text or "")


# ════════════════════════════════════════════════════════════════════
#  💱  2. VALYUTA
# ════════════════════════════════════════════════════════════════════

class CurrencyState(StatesGroup):
    convert = State()


CBU_URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/"
SHOWN_CCY = ["USD", "EUR", "RUB", "GBP", "KZT", "CNY", "TRY", "JPY"]
FLAGS = {
    "USD": "🇺🇸", "EUR": "🇪🇺", "RUB": "🇷🇺", "GBP": "🇬🇧",
    "KZT": "🇰🇿", "CNY": "🇨🇳", "TRY": "🇹🇷", "JPY": "🇯🇵",
}
_rates_cache: dict[str, Any] = {"t": 0.0, "data": None}


async def get_rates() -> dict[str, dict]:
    if _rates_cache["data"] and time.time() - _rates_cache["t"] < 600:
        return _rates_cache["data"]
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(CBU_URL) as r:
            r.raise_for_status()
            raw = await r.json(content_type=None)
    data = {item["Ccy"]: item for item in raw}
    _rates_cache.update(t=time.time(), data=data)
    return data


def rate_value(item: dict) -> float:
    nominal = float(item.get("Nominal") or 1) or 1.0
    return float(item["Rate"]) / nominal


def rates_text(rates: dict[str, dict]) -> str:
    any_item = next(iter(rates.values()))
    lines = [f"💱 <b>Valyuta kurslari</b>  <i>({escape(str(any_item.get('Date', '')))})</i>", ""]
    for ccy in SHOWN_CCY:
        item = rates.get(ccy)
        if not item:
            continue
        try:
            diff = float(item.get("Diff") or 0)
        except ValueError:
            diff = 0.0
        arrow = "🔺" if diff > 0 else "🔻" if diff < 0 else "▫️"
        lines.append(
            f"{FLAGS.get(ccy, '🏳️')} <b>{ccy}</b>  {fmt_num(rate_value(item))} so'm  {arrow} {abs(diff):.2f}"
        )
    lines.append("\n<i>Manba: O'zbekiston Respublikasi Markaziy banki</i>")
    return "\n".join(lines)


def currency_kb():
    b = InlineKeyboardBuilder()
    b.button(text="🔄 Yangilash", callback_data="cur:refresh")
    b.button(text="🧮 Konvertatsiya", callback_data="cur:conv")
    b.adjust(2)
    return b.as_markup()


@router.message(F.text == BTN_CURRENCY)
async def currency_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    msg = await m.answer("⠋ <b>Kurslar yuklanmoqda</b>")
    try:
        rates = await with_loading(msg, "Kurslar yuklanmoqda", get_rates())
    except Exception:
        log.exception("Valyuta xatosi")
        await safe_edit(msg, "⚠️ Kurslarni olib bo'lmadi. Keyinroq urinib ko'ring.")
        return
    await safe_edit(msg, rates_text(rates), currency_kb())


@router.callback_query(F.data == "cur:refresh")
async def currency_refresh(call: CallbackQuery) -> None:
    await call.answer("Yangilanmoqda...")
    if not isinstance(call.message, Message):
        return
    _rates_cache["t"] = 0.0
    try:
        rates = await with_loading(call.message, "Yangilanmoqda", get_rates(), min_time=1.0)
    except Exception:
        log.exception("Valyuta yangilash xatosi")
        await safe_edit(call.message, "⚠️ Kurslarni olib bo'lmadi.", currency_kb())
        return
    await safe_edit(call.message, rates_text(rates), currency_kb())


@router.callback_query(F.data == "cur:conv")
async def currency_conv_start(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(CurrencyState.convert)
    if isinstance(call.message, Message):
        await call.message.answer(
            "🧮 Miqdor va valyutani yozing.\nMasalan: <code>100 USD</code> yoki <code>500000 UZS</code>"
        )


@router.message(CurrencyState.convert, F.text)
async def currency_convert(m: Message) -> None:
    match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*([A-Za-z]{3})\s*", m.text or "")
    if not match:
        await m.answer("❗ Format: <code>100 USD</code>")
        return
    amount = float(match.group(1).replace(",", "."))
    ccy = match.group(2).upper()
    try:
        rates = await get_rates()
    except Exception:
        log.exception("Konvertatsiya xatosi")
        await m.answer("⚠️ Kurslarni olib bo'lmadi.")
        return
    if ccy == "UZS":
        lines = [f"💰 <b>{fmt_num(amount, 0)} UZS</b> ≈"]
        for c in ("USD", "EUR", "RUB"):
            if c in rates:
                lines.append(f"{FLAGS.get(c, '')} {fmt_num(amount / rate_value(rates[c]))} {c}")
        await m.answer("\n".join(lines))
    elif ccy in rates:
        total = amount * rate_value(rates[ccy])
        await m.answer(f"💰 {FLAGS.get(ccy, '')} <b>{fmt_num(amount)} {ccy}</b> ≈ <b>{fmt_num(total)} so'm</b>")
    else:
        await m.answer(f"🔎 «{escape(ccy)}» valyutasi topilmadi.")


# ════════════════════════════════════════════════════════════════════
#  🎮  3. O'YINLAR
# ════════════════════════════════════════════════════════════════════

GAMES = {
    "dice": ("🎲", "Kubik"),
    "dart": ("🎯", "Dart"),
    "basket": ("🏀", "Basketbol"),
    "foot": ("⚽", "Futbol"),
    "bowl": ("🎳", "Bouling"),
    "slot": ("🎰", "Slot"),
}


def games_kb():
    b = InlineKeyboardBuilder()
    for key, (emoji, title) in GAMES.items():
        b.button(text=f"{emoji} {title}", callback_data=f"game:{key}")
    b.adjust(2)
    return b.as_markup()


def game_comment(kind: str, v: int) -> str:
    if kind == "dice":
        return "🔥 Eng yuqori ball!" if v == 6 else "👍 Yomon emas!" if v >= 4 else "😅 Keyingisida omad!"
    if kind == "dart":
        return "🎯 Aniq markazga!" if v == 6 else "👏 Yaxshi nishon!" if v >= 4 else "😬 Chetroqqa ketdi"
    if kind == "basket":
        return "🏀 Savatga tushdi!" if v in (4, 5) else "❌ O'tkazib yubordi"
    if kind == "foot":
        return "⚽ GOOOL!" if v in (3, 4, 5) else "🧤 Darvozabon ushladi"
    if kind == "bowl":
        return "🎳 STRAYK!" if v == 6 else "👌 Yaxshi zarba!" if v >= 4 else "😅 Yana urinib ko'ring"
    if kind == "slot":
        if v == 64:
            return "🎰 JEKPOT! 777! 🎉"
        if v in (1, 22, 43):
            return "🎉 Uchta bir xil!"
        return "💸 Bu safar omad kelmadi"
    return ""


@router.message(F.text == BTN_GAMES)
async def games_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    await m.answer("🎮 <b>O'yinlar</b>\n\nO'yinni tanlang 👇", reply_markup=games_kb())


@router.callback_query(F.data.startswith("game:"))
async def game_play(call: CallbackQuery) -> None:
    await call.answer()
    if not isinstance(call.message, Message) or not call.data:
        return
    kind = call.data.split(":", 1)[1]
    if kind not in GAMES:
        return
    emoji, title = GAMES[kind]
    dice_msg = await call.message.answer_dice(emoji=emoji)
    value = dice_msg.dice.value if dice_msg.dice else 0
    await asyncio.sleep(3.6)  # animatsiya tugashini kutamiz
    await call.message.answer(
        f"{emoji} <b>{title}</b>: natija <b>{value}</b>\n{game_comment(kind, value)}",
        reply_markup=games_kb(),
    )


# ════════════════════════════════════════════════════════════════════
#  🔐  4. PAROL GENERATORI
# ════════════════════════════════════════════════════════════════════

SYMBOLS = "!@#$%^&*-_=+?"
ALPHABET = string.ascii_letters + string.digits + SYMBOLS


def generate_password(length: int) -> str:
    length = max(6, min(64, length))
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits, SYMBOLS]
    chars = [secrets.choice(p) for p in pools]
    chars += [secrets.choice(ALPHABET) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def password_kb():
    b = InlineKeyboardBuilder()
    for n in (8, 12, 16, 24, 32):
        b.button(text=f"🔑 {n}", callback_data=f"pw:{n}")
    b.adjust(5)
    return b.as_markup()


def strength_label(length: int) -> str:
    if length < 10:
        return "🟡 O'rtacha"
    if length < 16:
        return "🟢 Kuchli"
    return "💪 Juda kuchli"


@router.message(F.text == BTN_PASSWORD)
async def password_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    await m.answer("🔐 <b>Parol generatori</b>\n\nParol uzunligini tanlang 👇", reply_markup=password_kb())


@router.callback_query(F.data.startswith("pw:"))
async def password_make(call: CallbackQuery) -> None:
    await call.answer()
    if not isinstance(call.message, Message) or not call.data:
        return
    try:
        length = int(call.data.split(":", 1)[1])
    except ValueError:
        return
    msg = call.message
    for _ in range(5):  # "scramble" animatsiyasi
        noise = "".join(secrets.choice(ALPHABET) for _ in range(length))
        await safe_edit(msg, f"🔐 <b>Yaratilmoqda...</b>\n\n<code>{escape(noise)}</code>")
        await asyncio.sleep(0.45)
    pwd = generate_password(length)
    await safe_edit(
        msg,
        f"🔐 <b>Sizning parolingiz</b>\n\n<code>{escape(pwd)}</code>\n\n"
        f"📏 Uzunligi: <b>{length}</b>\n🛡 Xavfsizlik: {strength_label(length)}\n\n"
        "<i>Nusxalash uchun ustiga bosing. Yangisi uchun uzunlikni qayta tanlang.</i>",
        password_kb(),
    )


# ════════════════════════════════════════════════════════════════════
#  📷  5. QR KOD
# ════════════════════════════════════════════════════════════════════

class QRState(StatesGroup):
    text = State()


def build_qr(data: str) -> bytes:
    qr = qrcode.QRCode(box_size=12, border=3, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#1b1f3b", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@router.message(F.text == BTN_QR)
async def qr_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(QRState.text)
    await m.answer("📷 <b>QR kod</b>\n\nQR ga aylantirmoqchi bo'lgan matn yoki havolani yuboring:")


@router.message(QRState.text, F.text)
async def qr_make(m: Message) -> None:
    text = (m.text or "").strip()
    if not text:
        return
    if len(text) > 1000:
        await m.answer("❗ Matn juda uzun (maksimum 1000 belgi).")
        return
    msg = await m.answer("⠋ <b>QR kod yaratilmoqda</b>")
    try:
        png = await with_loading(msg, "QR kod yaratilmoqda", asyncio.to_thread(build_qr, text), min_time=1.2)
    except Exception:
        log.exception("QR xatosi")
        await safe_edit(msg, "⚠️ QR kod yaratib bo'lmadi.")
        return
    await m.bot.send_chat_action(m.chat.id, ChatAction.UPLOAD_PHOTO)
    await m.answer_photo(
        BufferedInputFile(png, filename="qr.png"),
        caption="✅ <b>QR kod tayyor!</b>\nYana yaratish uchun matn yuboring.",
    )
    await safe_edit(msg, "✅ <b>Tayyor!</b>")


# ════════════════════════════════════════════════════════════════════
#  🧮  6. KALKULYATOR
# ════════════════════════════════════════════════════════════════════

class CalcState(StatesGroup):
    active = State()


class CalcError(Exception):
    pass


BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
    ast.Pow: operator.pow,
}
UNARY_OPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}
CALC_FUNCS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "ln": math.log, "log": math.log10, "abs": abs, "round": round,
}
CALC_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in CALC_CONSTS:
        return CALC_CONSTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 1000 or (abs(left) > 1e6 and abs(right) > 100)):
            raise CalcError("Daraja juda katta")
        return BIN_OPS[type(node.op)](left, right)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in CALC_FUNCS
        and not node.keywords
    ):
        return CALC_FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise CalcError("Noto'g'ri ifoda")


def safe_calc(expr: str) -> str:
    expr = (
        expr.replace("^", "**").replace("×", "*").replace("÷", "/")
        .replace("−", "-").replace(",", ".").strip()
    )
    if not expr:
        raise CalcError("Ifoda bo'sh")
    if len(expr) > 100:
        raise CalcError("Ifoda juda uzun")
    try:
        result = _eval(ast.parse(expr, mode="eval"))
    except CalcError:
        raise
    except ZeroDivisionError:
        raise CalcError("0 ga bo'lish mumkin emas")
    except OverflowError:
        raise CalcError("Natija juda katta")
    except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
        raise CalcError("Noto'g'ri ifoda")
    if isinstance(result, float):
        if not math.isfinite(result):
            raise CalcError("Natija aniqlanmadi")
        if result == int(result) and abs(result) < 1e15:
            return str(int(result))
        return f"{result:.10g}"
    return str(result)


CALC_KEYS = [
    ["C", "(", ")", "⌫"],
    ["7", "8", "9", "÷"],
    ["4", "5", "6", "×"],
    ["1", "2", "3", "−"],
    ["0", ".", "=", "+"],
]
CALC_TOKEN = {"÷": "/", "×": "*", "−": "-", "⌫": "B"}
CALC_MEM: dict[tuple[int, int], str] = {}


def calc_kb():
    b = InlineKeyboardBuilder()
    for row in CALC_KEYS:
        for key in row:
            b.button(text=key, callback_data=f"calc:{CALC_TOKEN.get(key, key)}")
    b.adjust(4, 4, 4, 4, 4)
    return b.as_markup()


def calc_text(expr: str, note: str = "") -> str:
    shown = expr.replace("*", "×").replace("/", "÷") or "0"
    text = f"🧮 <b>Kalkulyator</b>\n\n<code>{escape(shown)}</code>"
    if note:
        text += f"\n\n{note}"
    return text + "\n\n<i>Yoki ifodani matn qilib yozing: 2+2*3, sqrt(16), 2^10</i>"


@router.message(F.text == BTN_CALC)
async def calc_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(CalcState.active)
    sent = await m.answer(calc_text(""), reply_markup=calc_kb())
    CALC_MEM[(m.chat.id, sent.message_id)] = ""
    while len(CALC_MEM) > 500:
        CALC_MEM.pop(next(iter(CALC_MEM)))


@router.callback_query(F.data.startswith("calc:"))
async def calc_press(call: CallbackQuery) -> None:
    await call.answer()
    if not isinstance(call.message, Message) or not call.data:
        return
    key = call.data.split(":", 1)[1]
    mem_key = (call.message.chat.id, call.message.message_id)
    expr = CALC_MEM.get(mem_key, "")
    note = ""
    if key == "C":
        expr = ""
    elif key == "B":
        expr = expr[:-1]
    elif key == "=":
        if expr:
            try:
                result = safe_calc(expr)
                note = f"✅ <b>{escape(expr.replace('*', '×').replace('/', '÷'))} = {escape(result)}</b>"
                expr = result
            except CalcError as e:
                note = f"❌ {escape(str(e))}"
    elif len(expr) < 60:
        expr += key
    CALC_MEM[mem_key] = expr
    await safe_edit(call.message, calc_text(expr, note), calc_kb())


@router.message(CalcState.active, F.text)
async def calc_text_input(m: Message) -> None:
    expr = m.text or ""
    try:
        result = safe_calc(expr)
        await m.answer(f"🧮 <code>{escape(expr)}</code>\n= <b>{escape(result)}</b>")
    except CalcError as e:
        await m.answer(f"❌ {escape(str(e))}")


# ════════════════════════════════════════════════════════════════════
#  ⏰  7. ESLATMA
# ════════════════════════════════════════════════════════════════════

class ReminderState(StatesGroup):
    minutes = State()
    text = State()


async def reminder_job(bot: Bot, chat_id: int, delay: int, text: str) -> None:
    await asyncio.sleep(delay)
    try:
        msg = await bot.send_message(chat_id, "🔔 <b>Eslatma!</b>")
        for frame in ("🔕 <b>Eslatma!</b>", "🔔 <b>Eslatma!</b>", "⏰ <b>ESLATMA!</b>"):
            await asyncio.sleep(0.6)
            await safe_edit(msg, frame)
        await bot.send_message(chat_id, f"⏰ <b>Vaqt bo'ldi!</b>\n\n📝 {escape(text)}")
    except Exception:
        log.exception("Eslatma yuborilmadi")


@router.message(F.text == BTN_REMIND)
async def remind_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(ReminderState.minutes)
    await m.answer(
        "⏰ <b>Eslatma</b>\n\nNecha daqiqadan keyin eslatay? (1 dan 1440 gacha, raqam yozing)"
    )


@router.message(ReminderState.minutes, F.text)
async def remind_minutes(m: Message, state: FSMContext) -> None:
    try:
        minutes = int((m.text or "").strip())
    except ValueError:
        await m.answer("❗ Iltimos, faqat butun son yozing. Masalan: <code>15</code>")
        return
    if not 1 <= minutes <= 1440:
        await m.answer("❗ Son 1 dan 1440 gacha bo'lishi kerak.")
        return
    await state.update_data(minutes=minutes)
    await state.set_state(ReminderState.text)
    await m.answer("📝 Nimani eslatay? Matnni yozing:")


@router.message(ReminderState.text, F.text)
async def remind_text(m: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    minutes = int(data.get("minutes", 1))
    text = (m.text or "").strip()[:500]
    spawn(reminder_job(m.bot, m.chat.id, minutes * 60, text))
    msg = await m.answer("⏳ <b>Eslatma o'rnatilmoqda...</b>")
    for p in (0, 35, 70, 100):
        await safe_edit(msg, f"⏳ <b>Eslatma o'rnatilmoqda...</b>\n<code>{progress_bar(p)}</code>")
        await asyncio.sleep(0.4)
    await safe_edit(
        msg,
        f"✅ <b>Eslatma o'rnatildi!</b>\n\n⏱ {minutes} daqiqadan keyin\n📝 {escape(text)}",
    )


# ════════════════════════════════════════════════════════════════════
#  🧠  8. VIKTORINA
# ════════════════════════════════════════════════════════════════════

QUIZ = [
    {"q": "Amir Temur qaysi shaharda tug'ilgan?", "o": ["Samarqand", "Buxoro", "Shahrisabz", "Xiva"], "a": 2},
    {"q": "Quyosh sistemasidagi eng katta sayyora qaysi?", "o": ["Saturn", "Yupiter", "Neptun", "Yer"], "a": 1},
    {"q": "Suvning kimyoviy formulasi qanday?", "o": ["CO₂", "O₂", "H₂O", "NaCl"], "a": 2},
    {"q": "Python dasturlash tilini kim yaratgan?", "o": ["Linus Torvalds", "Guido van Rossum", "Bill Gates", "Elon Musk"], "a": 1},
    {"q": "Mirzo Ulug'bek qaysi fan bilan shug'ullangan?", "o": ["Astronomiya", "Tibbiyot", "Kimyo", "Geografiya"], "a": 0},
    {"q": "Kattalarda nechta suyak bor?", "o": ["186", "206", "226", "256"], "a": 1},
    {"q": "Yer yuzidagi eng katta okean qaysi?", "o": ["Atlantika", "Hind", "Shimoliy Muz", "Tinch"], "a": 3},
    {"q": "«Alpomish» qaysi janrga kiradi?", "o": ["Doston", "Ertak", "Masal", "Roman"], "a": 0},
    {"q": "HTML nima?", "o": ["Dasturlash tili", "Belgilash tili", "Ma'lumotlar bazasi", "Operatsion tizim"], "a": 1},
    {"q": "Al-Xorazmiy qaysi fan asoschilaridan biri?", "o": ["Algebra", "Biologiya", "Tarix", "Falsafa"], "a": 0},
    {"q": "Registon maydoni qaysi shaharda joylashgan?", "o": ["Toshkent", "Buxoro", "Xiva", "Samarqand"], "a": 3},
    {"q": "Yorug'lik tezligi taxminan qancha?", "o": ["300 000 km/s", "30 000 km/s", "3 000 km/s", "3 000 000 km/s"], "a": 0},
    {"q": "Telegram messenjeri qaysi yili ishga tushgan?", "o": ["2009", "2011", "2013", "2015"], "a": 2},
]
QUIZ_SCORES: dict[int, list[int]] = {}  # user_id -> [to'g'ri, jami]


def quiz_question_text(qid: int, user_id: int) -> str:
    correct, total = QUIZ_SCORES.get(user_id, [0, 0])
    return (
        f"🧠 <b>Viktorina</b>   🏆 Ball: <b>{correct}/{total}</b>\n\n"
        f"❓ <b>{escape(QUIZ[qid]['q'])}</b>"
    )


def quiz_kb(qid: int):
    b = InlineKeyboardBuilder()
    order = list(range(len(QUIZ[qid]["o"])))
    random.shuffle(order)
    for idx in order:
        b.button(text=QUIZ[qid]["o"][idx], callback_data=f"qz:{qid}:{idx}")
    b.adjust(1)
    return b.as_markup()


def next_kb():
    b = InlineKeyboardBuilder()
    b.button(text="➡️ Keyingi savol", callback_data="qn")
    return b.as_markup()


@router.message(F.text == BTN_QUIZ)
async def quiz_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    uid = m.from_user.id if m.from_user else 0
    QUIZ_SCORES[uid] = [0, 0]
    qid = random.randrange(len(QUIZ))
    await m.answer(quiz_question_text(qid, uid), reply_markup=quiz_kb(qid))


@router.callback_query(F.data == "qn")
async def quiz_next(call: CallbackQuery) -> None:
    await call.answer()
    if not isinstance(call.message, Message):
        return
    uid = call.from_user.id
    qid = random.randrange(len(QUIZ))
    await safe_edit(call.message, quiz_question_text(qid, uid), quiz_kb(qid))


@router.callback_query(F.data.startswith("qz:"))
async def quiz_answer(call: CallbackQuery) -> None:
    if not isinstance(call.message, Message) or not call.data:
        await call.answer()
        return
    try:
        _, qid_s, idx_s = call.data.split(":")
        qid, idx = int(qid_s), int(idx_s)
        question = QUIZ[qid]
        question["o"][idx]
    except (ValueError, IndexError):
        await call.answer()
        return
    uid = call.from_user.id
    score = QUIZ_SCORES.setdefault(uid, [0, 0])
    score[1] += 1
    ok = idx == question["a"]
    if ok:
        score[0] += 1
    await call.answer("✅ To'g'ri!" if ok else "❌ Noto'g'ri", show_alert=False)

    lines = [f"🧠 <b>Viktorina</b>   🏆 Ball: <b>{score[0]}/{score[1]}</b>", "", f"❓ <b>{escape(question['q'])}</b>", ""]
    for i, opt in enumerate(question["o"]):
        if i == question["a"]:
            lines.append(f"✅ <b>{escape(opt)}</b>")
        elif i == idx:
            lines.append(f"❌ <s>{escape(opt)}</s>")
        else:
            lines.append(f"▫️ {escape(opt)}")
    lines.append("")
    lines.append("🎉 <b>Barakalla!</b>" if ok else "😔 <b>Afsus, xato.</b>")
    await safe_edit(call.message, "\n".join(lines), next_kb())


# ════════════════════════════════════════════════════════════════════
#  🛟  FALLBACK VA XATOLARNI USHLASH
# ════════════════════════════════════════════════════════════════════

@router.message(F.text, StateFilter(None))
async def fallback(m: Message) -> None:
    await m.answer("🤔 Tushunmadim. Iltimos, menyudan bo'lim tanlang 👇", reply_markup=main_kb())


@router.errors()
async def on_error(event: ErrorEvent) -> bool:
    log.error("Kutilmagan xato: %s", event.exception, exc_info=event.exception)
    return True


# ════════════════════════════════════════════════════════════════════
#  ▶️  ISHGA TUSHIRISH
# ════════════════════════════════════════════════════════════════════

async def main() -> None:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("❌ BOT_TOKEN topilmadi. @BotFather dan token oling va BOT_TOKEN ga yozing.")

    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await bot.set_my_commands([
        BotCommand(command="start", description="Botni ishga tushirish"),
        BotCommand(command="menu", description="Asosiy menyu"),
        BotCommand(command="help", description="Yordam"),
        BotCommand(command="cancel", description="Bekor qilish"),
    ])
    await bot.delete_webhook(drop_pending_updates=True)
    me = await bot.get_me()
    log.info("Bot ishga tushdi: @%s", me.username)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Bot to'xtatildi.")
