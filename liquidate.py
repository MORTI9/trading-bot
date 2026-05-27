import asyncio
import os
from dotenv import load_dotenv

load_dotenv()

from src.arenago_client import ArenaGoClient
from src.database import SessionLocal, OpenOrder
from sqlalchemy import update


async def liquidate_all():
    client = ArenaGoClient()
    if not client.configured:
        print("Ошибка: ARENAGO_API_TOKEN не задан!")
        return

    print(f"Подключение к боту: {client.bot_name}...")
    positions = await client.get_positions()

    closed_count = 0
    for pos in positions:
        secid = pos.get("secid")
        qty = int(pos.get("position", 0))

        if qty == 0:
            continue

        # ЛОГИКА ЗАКРЫТИЯ: если > 0, то продаем. Если < 0 (шорт), то ПОКУПАЕМ!
        direction = "S" if qty > 0 else "B"
        abs_qty = abs(qty)

        action_name = "ПРОДАЖА (закрытие лонга)" if direction == "S" else "ОТКУП (закрытие шорта)"
        print(f"Ликвидация {secid}: {action_name} {abs_qty} шт...")

        try:
            await client.submit_order(secid=secid, direction=direction, quantity=abs_qty)
            closed_count += 1
        except Exception as e:
            print(f"Ошибка при закрытии {secid}: {e}")

    # Очищаем локальную базу данных бота, чтобы он "забыл" об этих позициях
    with SessionLocal() as session:
        session.execute(update(OpenOrder).where(OpenOrder.status == 'open').values(status='closed'))
        session.commit()

    print(f"\nЛиквидация завершена. Закрыто позиций: {closed_count}")


if __name__ == "__main__":
    asyncio.run(liquidate_all())