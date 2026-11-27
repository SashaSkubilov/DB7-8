# queries_store.py
import json
from pathlib import Path
from config import CUSTOM_QUERIES_FILE

DEFAULT_QUERIES = [
    # --- Лабораторная работа №5 (выборка, фильтрация, сортировка, JOIN, функции) ---
    {
        "lab": "ЛР5",
        "title": "Список абонементов дороже 100 с сортировкой по цене (убывание)",
        "sql": """
            SELECT "id_абонемента", "Название", "Срок (дней)", "Макс. визитов", "Цена"
            FROM public."Абонемент"
            WHERE "Цена" > 100
            ORDER BY "Цена" DESC;
        """.strip(),
    },
    {
        "lab": "ЛР5",
        "title": "Договоры с информацией о клиенте и абонементе (JOIN)",
        "sql": """
            SELECT d."id_договора", d."Дата покупки", d."Дата окончания", d."Осталось визитов",
                   k."ФИО" AS "Клиент", a."Название" AS "Абонемент", a."Цена"
            FROM public."Договор" d
            JOIN public."Клиент" k ON d."id_клиента" = k."id_клиента"
            JOIN public."Абонемент" a ON d."id_абонемента" = a."id_абонемента"
            ORDER BY d."id_договора";
        """.strip(),
    },
    {
        "lab": "ЛР5",
        "title": "Посещения с расчетом итоговой стоимости после скидки",
        "sql": """
            SELECT "id_посещения", "id_договора", "Время входа", "Стоимость", "Скидка",
                   ROUND("Стоимость" * (1 - COALESCE("Скидка", 0) / 100.0), 2) AS "Итого_к_оплате",
                   "Способ оплаты"
            FROM public."Посещение"
            ORDER BY "id_посещения";
        """.strip(),
    },

    # --- Лабораторная работа №6 (агрегаты, GROUP BY, HAVING, подзапросы, множества, WITH) ---
    {
        "lab": "ЛР6",
        "title": "Статистика по абонементам: число договоров и сумма остатка визитов",
        "sql": """
            SELECT "id_абонемента",
                   COUNT("id_договора") AS "Кол-во_договоров",
                   COALESCE(SUM("Осталось визитов"), 0) AS "Сумма_остатка_визитов"
            FROM public."Договор"
            GROUP BY "id_абонемента"
            HAVING COUNT("id_договора") >= 1
            ORDER BY "Кол-во_договоров" DESC;
        """.strip(),
    },
    {
        "lab": "ЛР6",
        "title": "Клубы с долей в общем бюджете сети (скалярный подзапрос в SELECT)",
        "sql": """
            SELECT "Название", "Бюджет",
                   (SELECT SUM("Бюджет") FROM public."Клуб плавания") AS "Общий_бюджет",
                   ROUND(("Бюджет" * 100.0) / NULLIF((SELECT SUM("Бюджет") FROM public."Клуб плавания"), 0), 2) AS "Доля_в_бюджете_%"
            FROM public."Клуб плавания"
            ORDER BY "Доля_в_бюджете_%" DESC;
        """.strip(),
    },
    {
        "lab": "ЛР6",
        "title": "Абонементы дороже средней цены по каталогу (подзапрос в WHERE)",
        "sql": """
            SELECT "id_абонемента", "Название", "Срок (дней)", "Цена"
            FROM public."Абонемент"
            WHERE "Цена" > (SELECT AVG("Цена") FROM public."Абонемент")
            ORDER BY "Цена" DESC;
        """.strip(),
    },
    {
        "lab": "ЛР6",
        "title": "Договоры без зафиксированных посещений (оператор EXCEPT)",
        "sql": """
            SELECT "id_договора", "Дата покупки", "Дата окончания"
            FROM public."Договор"
            EXCEPT
            SELECT d."id_договора", d."Дата покупки", d."Дата окончания"
            FROM public."Посещение" p
            JOIN public."Договор" d ON p."id_договора" = d."id_договора"
            ORDER BY "id_договора";
        """.strip(),
    },
    {
        "lab": "ЛР6",
        "title": "Сегментация абонементов на Премиум и Стандарт (предложение WITH)",
        "sql": """
            WITH premium_abonements AS (
                SELECT "Название", "Цена"
                FROM public."Абонемент"
                WHERE "Цена" > 150.00
            ),
            standard_abonements AS (
                SELECT "Название", "Цена"
                FROM public."Абонемент"
                WHERE "Цена" <= 150.00
            )
            SELECT "Название", "Цена", 'Премиум' AS "Категория" FROM premium_abonements
            UNION ALL
            SELECT "Название", "Цена", 'Стандарт' AS "Категория" FROM standard_abonements
            ORDER BY "Цена" DESC;
        """.strip(),
    },
]


def load_all_queries() -> list[dict]:
    queries = list(DEFAULT_QUERIES)
    path = Path(CUSTOM_QUERIES_FILE)
    if path.exists():
        try:
            custom = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(custom, list):
                for item in custom:
                    if isinstance(item, dict) and "title" in item and "sql" in item:
                        queries.append({
                            "lab": item.get("lab", "Пользовательский"),
                            "title": item["title"],
                            "sql": item["sql"],
                        })
        except (json.JSONDecodeError, OSError):
            pass
    return queries


def save_custom_query(title: str, sql: str, lab: str = "Сохраненный") -> None:
    path = Path(CUSTOM_QUERIES_FILE)
    existing = []
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                existing = data
        except (json.JSONDecodeError, OSError):
            existing = []

    existing.append({
        "lab": lab.strip() or "Сохраненный",
        "title": title.strip(),
        "sql": sql.strip(),
    })
    path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")