import os
import asyncio
import logging
import urllib.request
import json
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    ReplyKeyboardMarkup, 
    KeyboardButton, 
    LabeledPrice, 
    PreCheckoutQuery
)
from openai import OpenAI
from faster_whisper import WhisperModel

import db  # Подключаем работу с SQLite БД

# 1. Загрузка переменных окружения (.env)
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

# 2. Настройка клиента OpenRouter
client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)

# 3. Настройка логирования и загрузка модели Whisper ('small')
logging.basicConfig(level=logging.INFO)
logging.info("Загрузка локальной модели Whisper ('small')...")
whisper_model = WhisperModel("small", device="cpu", compute_type="int8")

# 4. Инициализация Telegram-бота и FSM
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# Папка для временных аудиофайлов
OS_TEMP_DIR = "temp_media"
os.makedirs(OS_TEMP_DIR, exist_ok=True)

PRESET_MODELS = {
    "auto": "⚡ Автоподбор",
    "meta-llama/llama-3.3-70b-instruct:free": "🦙 Llama 3.3 70B",
    "deepseek/deepseek-r1:free": "🧠 DeepSeek R1",
    "qwen/qwen-2.5-72b-instruct:free": "🐉 Qwen 2.5 72B",
    "google/gemma-2-9b-it:free": "💎 Gemma 2 9B"
}

SMM_PROMPT = """Ты — профессиональный SMM-редактор для Telegram-каналов.
Преврати предоставленный текст в готовый текстовый пост для Telegram:

1. Придумай короткий, цепляющий заголовок (выдели его жирным шрифтом в формате HTML: <b>Заголовок</b>).
2. Разбей текст на логические абзацы (не больше 2–3 предложений в блоке) для легкого чтения с экрана телефона.
3. Полностью убери слова-паразиты, заминки, повторы и оговорки, но сохрани естественный, живой авторский стиль.
4. Исправь ошибки автоматического распознавания речи (фонетические опечатки, названия, неверные окончания). Строго опирайся только на факты из текста, не придумывай несуществующие модели техники или факты!
5. Добавь 2–4 уместных эмодзи по смыслу.
6. Выдай ТОЛЬКО финальный текст поста в разметке HTML, без своих комментариев и вводных фраз.
"""

# --- Клавиатуры ---

async def get_main_keyboard(user_id: int):
    """Главная клавиатура с динамической проверкой подписки из БД."""
    user = await db.get_or_create_user(user_id)
    is_pro = user["is_pro"]
    star_btn = "🌟 PRO активен" if is_pro else "⭐ Купить PRO (50 Stars)"
    
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🧠 Выбрать модель")],
            [KeyboardButton(text=star_btn)]
        ],
        resize_keyboard=True
    )

def get_models_keyboard(current_slug: str):
    """Клавиатура выбора нейросетей."""
    buttons = []
    for slug, name in PRESET_MODELS.items():
        prefix = "✅ " if slug == current_slug else ""
        buttons.append([KeyboardButton(text=f"{prefix}{name}")])
    buttons.append([KeyboardButton(text="⬅️ Назад")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

# --- Функции ---

def get_active_free_models():
    """Динамически получает актуальный список бесплатных моделей из OpenRouter API."""
    try:
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/models", 
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode())
            free_models = [m["id"] for m in data.get("data", []) if ":free" in m.get("id", "")]
            if free_models:
                return free_models
    except Exception as e:
        logging.warning(f"Не удалось получить список моделей: {e}")
    
    return [
        "meta-llama/llama-3.3-70b-instruct:free",
        "deepseek/deepseek-r1:free",
        "qwen/qwen-2.5-72b-instruct:free",
        "google/gemma-2-9b-it:free"
    ]

# --- Обработчики команд и меню ---

@dp.message(Command("start"))
async def start_handler(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    await db.get_or_create_user(user_id)
    
    await message.answer(
        "👋 <b>Привет! Я твой SMM-помощник.</b>\n\n"
        "Отправь мне свои мысли для поста:\n"
        "• 🎤 <b>Голосовым сообщением</b> или <b>кружочком</b>\n"
        "• 📝 <b>Обычным текстом</b>\n\n"
        "📸 <i>Фотографию можно прикрепить по желанию.</i>\n\n"
        "Выбрать нейросеть или оформить подписку можно в меню ниже 👇",
        reply_markup=await get_main_keyboard(user_id),
        parse_mode="HTML"
    )

# --- ОПЛАТА TELEGRAM STARS ---

@dp.message(F.text.startswith("⭐ Купить PRO"))
async def send_stars_invoice(message: types.Message):
    """Отправка чека на оплату Звёздами."""
    await message.answer_invoice(
        title="PRO подписка SMM-бота",
        description="Доступ к приоритетной генерации постов, выбору быстрых моделей и продвинутым функциям на 30 дней.",
        payload="pro_subscription_30days",
        currency="XTR",
        provider_token="",
        prices=[
            LabeledPrice(label="PRO Подписка", amount=50)
        ],
        start_parameter="buy_pro_stars"
    )

@dp.message(F.text == "🌟 PRO активен")
async def pro_status_handler(message: types.Message):
    await message.answer("🎉 У вас активирована <b>PRO-подписка</b>! Наслаждайтесь безлимитной генерацией и приоритетным доступом.", parse_mode="HTML")

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    """Подтверждение готовности принять платёж от Telegram."""
    await pre_checkout_query.answer(ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: types.Message):
    """Обработка успешного платежа и выдача PRO в БД."""
    user_id = message.from_user.id
    await db.set_user_pro(user_id, True)
    
    stars_paid = message.successful_payment.total_amount
    
    await message.answer(
        f"🔥 <b>Спасибо за покупку!</b>\n\n"
        f"Оплата на <b>{stars_paid} ⭐ Stars</b> прошла успешно.\n"
        f"Вам зачислен PRO-статус! Все ограничения по генерациям сняты.",
        reply_markup=await get_main_keyboard(user_id),
        parse_mode="HTML"
    )

# --- МЕНЮ МОДЕЛЕЙ И НАВИГАЦИЯ ---

@dp.message(F.text == "🧠 Выбрать модель")
@dp.message(Command("model"))
async def model_menu_handler(message: types.Message):
    user_id = message.from_user.id
    user_data = await db.get_or_create_user(user_id)
    current = user_data["selected_model"]
    
    await message.answer(
        "🧠 <b>Выбери нейросеть из меню ниже:</b>\n\n"
        "• <b>Llama 3.3 70B</b> и <b>DeepSeek R1</b> — идеальны для сложных, точных текстов.\n"
        "• <b>Автоподбор</b> — выбирает первую рабочую модель на сервере.",
        reply_markup=get_models_keyboard(current),
        parse_mode="HTML"
    )

@dp.message(F.text == "⬅️ Назад")
async def back_to_main_menu(message: types.Message):
    user_id = message.from_user.id
    await message.answer(
        "📍 Вернулись в главное меню. Жду твой текст или голосовое!",
        reply_markup=await get_main_keyboard(user_id)
    )

@dp.message(F.text & F.text.func(lambda text: text and any(text.replace("✅ ", "") == name for name in PRESET_MODELS.values())))
async def select_model_handler(message: types.Message):
    user_id = message.from_user.id
    clean_text = message.text.replace("✅ ", "")
    
    selected_slug = "auto"
    for slug, name in PRESET_MODELS.items():
        if name == clean_text:
            selected_slug = slug
            break
            
    await db.set_user_model(user_id, selected_slug)
    
    await message.answer(
        f"✅ Выбрана нейросеть: <b>{clean_text}</b>\n\nПрисылай текст или голосовое для генерации поста!",
        reply_markup=get_models_keyboard(selected_slug),
        parse_mode="HTML"
    )

# --- ГЕНЕРАЦИЯ И АУДИО ---

async def generate_and_send_post(message: types.Message, state: FSMContext, text_content: str):
    user_id = message.from_user.id
    
    # 1. Проверяем доступность генерации по лимитам
    can_gen, remaining = await db.can_user_generate(user_id)
    if not can_gen:
        await message.answer(
            "⚠️ <b>Дневной лимит исчерпан!</b>\n\n"
            "На бесплатном тарифе доступно 3 генерации в день. Лимиты обновятся в полночь.\n\n"
            "⭐ Нажми <b>Купить PRO</b> в меню, чтобы генерировать посты без ограничений!",
            reply_markup=await get_main_keyboard(user_id),
            parse_mode="HTML"
        )
        return

    user_data = await db.get_or_create_user(user_id)
    selected_model = user_data["selected_model"]

    data = await state.get_data()
    photo_id = data.get("photo_id")

    status_msg = await message.reply("⏳ Генерирую пост...")

    if selected_model != "auto":
        models_to_try = [selected_model] + get_active_free_models()
    else:
        models_to_try = get_active_free_models()

    response = None

    for model_slug in models_to_try:
        try:
            logging.info(f"Запрос в модель: {model_slug}")
            response = client.chat.completions.create(
                model=model_slug,
                messages=[
                    {"role": "system", "content": SMM_PROMPT},
                    {"role": "user", "content": f"Исходный текст: {text_content}"}
                ]
            )
            if response and response.choices:
                break
        except Exception as e:
            logging.warning(f"Модель {model_slug} недоступна: {e}")

    try:
        if not response or not response.choices:
            raise Exception("Ни одна из доступных нейросетей не ответила.")

        post_text = response.choices[0].message.content.strip()

        # Учитываем успешную генерацию в БД
        await db.increment_generation(user_id)

        if photo_id:
            await message.answer_photo(photo=photo_id, caption=post_text, parse_mode="HTML")
        else:
            await message.answer(text=post_text, parse_mode="HTML")

        await status_msg.delete()
        await state.clear()

    except Exception as e:
        logging.error(f"Ошибка при обработке поста: {e}")
        await status_msg.edit_text("❌ Произошла ошибка при генерации. Попробуй выбрать другую модель в меню.")

@dp.message(F.photo)
async def handle_photo(message: types.Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    await state.update_data(photo_id=photo_id)
    
    if message.caption:
        await generate_and_send_post(message, state, message.caption)
    else:
        await message.reply(
            "📸 Фото принято! Теперь пришли <b>текст</b>, <b>голосовое сообщение</b> или <b>кружочек</b>.", 
            parse_mode="HTML"
        )

@dp.message(F.voice | F.video_note)
async def handle_audio(message: types.Message, state: FSMContext):
    status_msg = await message.reply("🎙️ Расшифровываю голосовое сообщение...")

    file_id = message.voice.file_id if message.voice else message.video_note.file_id
    ext = ".ogg" if message.voice else ".mp4"
    audio_path = os.path.join(OS_TEMP_DIR, f"{file_id}{ext}")

    try:
        file_info = await bot.get_file(file_id)
        await bot.download_file(file_info.file_path, audio_path)

        segments, _ = whisper_model.transcribe(
            audio_path, 
            language="ru",
            initial_prompt="Грамотная русская речь, названия гаджетов, брендов, имена и правильная орфография."
        )
        transcribed_text = " ".join([segment.text for segment in segments]).strip()

        await status_msg.delete()

        if not transcribed_text:
            await message.reply("❌ Не удалось разобрать речь в аудиозаписи.")
            return

        await generate_and_send_post(message, state, transcribed_text)

    except Exception as e:
        logging.error(f"Ошибка при распознавании аудио: {e}")
        await status_msg.edit_text("❌ Ошибка при распознавании аудио.")
    finally:
        if os.path.exists(audio_path):
            os.remove(audio_path)

@dp.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: types.Message, state: FSMContext):
    await generate_and_send_post(message, state, message.text)

async def main():
    # Инициализация базы данных при запуске
    await db.init_db()
    print("🚀 Бот и база данных SQLite успешно запущены!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())