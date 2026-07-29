import aiosqlite
from datetime import datetime
from typing import Tuple

DB_NAME = "smm_bot.db"
FREE_DAILY_LIMIT = 3  # Лимит генераций в день для бесплатных пользователей

async def init_db():
    """Создаёт таблицу пользователей при первом запуске."""
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                is_pro INTEGER DEFAULT 0,
                daily_count INTEGER DEFAULT 0,
                last_date TEXT DEFAULT '',
                selected_model TEXT DEFAULT 'auto'
            )
        """)
        await db.commit()

async def get_or_create_user(user_id: int):
    """Возвращает данные пользователя или создаёт нового в базе."""
    today = datetime.now().strftime("%Y-%m-%d")
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT is_pro, daily_count, last_date, selected_model FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            
        if not row:
            # Новый пользователь
            await db.execute(
                "INSERT INTO users (user_id, is_pro, daily_count, last_date, selected_model) VALUES (?, 0, 0, ?, 'auto')",
                (user_id, today)
            )
            await db.commit()
            return {"is_pro": False, "daily_count": 0, "last_date": today, "selected_model": "auto"}
        
        is_pro, daily_count, last_date, selected_model = row
        
        # Если наступил новый день — сбрасываем дневной счётчик
        if last_date != today:
            daily_count = 0
            last_date = today
            await db.execute(
                "UPDATE users SET daily_count = 0, last_date = ? WHERE user_id = ?",
                (today, user_id)
            )
            await db.commit()
            
        return {
            "is_pro": bool(is_pro),
            "daily_count": daily_count,
            "last_date": last_date,
            "selected_model": selected_model
        }

async def can_user_generate(user_id: int) -> Tuple[bool, int]:
    """Проверяет, доступна ли генерация (возвращает True/False и количество оставшихся попыток)."""
    user = await get_or_create_user(user_id)
    
    if user["is_pro"]:
        return True, 999  # Для PRO безлимитно
    
    remaining = FREE_DAILY_LIMIT - user["daily_count"]
    if remaining > 0:
        return True, remaining
    return False, 0

async def increment_generation(user_id: int):
    """Списывает 1 генерацию из дневного лимита."""
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE users SET daily_count = daily_count + 1, last_date = ? WHERE user_id = ?",
            (today, user_id)
        )
        await db.commit()

async def set_user_pro(user_id: int, status: bool = True):
    """Выдаёт или отзывает PRO-статус."""
    await get_or_create_user(user_id)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE users SET is_pro = ? WHERE user_id = ?",
            (1 if status else 0, user_id)
        )
        await db.commit()

async def set_user_model(user_id: int, model_slug: str):
    """Сохраняет выбранную пользователем модель."""
    await get_or_create_user(user_id)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE users SET selected_model = ? WHERE user_id = ?",
            (model_slug, user_id)
        )
        await db.commit()