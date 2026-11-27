# db_manager.py
import os
import subprocess
from pathlib import Path
import psycopg
from psycopg import sql
from config import BACKUPS_DIR, DB_CONFIG, PG_DUMP_PATH, PSQL_PATH


def _resolve_pg_tool(configured_path: str, exe_name: str) -> str:
    if configured_path and configured_path != exe_name and Path(configured_path).exists():
        return configured_path
    default_win = Path(rf"C:\Program Files\PostgreSQL\18\bin\{exe_name}.exe")
    if default_win.exists():
        return str(default_win)
    return configured_path or exe_name


class DatabaseManager:
    def __init__(self, db_config: dict | None = None):
        self.cfg = db_config or DB_CONFIG

    def get_connection(self):
        return psycopg.connect(
            host=self.cfg["host"],
            port=self.cfg["port"],
            dbname=self.cfg["dbname"],
            user=self.cfg["user"],
            password=self.cfg["password"],
        )

    def test_connection(self) -> tuple[bool, str]:
        try:
            with self.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT version();")
                    ver = cur.fetchone()[0]
            return True, f"Подключение успешно ({ver.split(',')[0]})"
        except Exception as exc:
            return False, f"Ошибка подключения: {exc}"

    def list_tables(self) -> list[str]:
        query = """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name;
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                return [row[0] for row in cur.fetchall()]

    def get_columns(self, table_name: str) -> list[dict]:
        query = """
            SELECT column_name, data_type, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position;
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (table_name,))
                rows = cur.fetchall()
        return [
            {
                "name": r[0],
                "type": r[1],
                "nullable": r[2],
                "default": r[3],
            }
            for r in rows
        ]

    def fetch_table(
        self,
        table_name: str,
        filter_col: str | None = None,
        filter_val: str | None = None,
    ) -> tuple[list[str], list[tuple]]:
        cols_info = self.get_columns(table_name)
        col_names = [c["name"] for c in cols_info]
        if not col_names:
            return [], []

        select_sql = sql.SQL("SELECT * FROM public.{}").format(sql.Identifier(table_name))
        params: list = []

        if filter_col and filter_val is not None and filter_val.strip() != "":
            select_sql = sql.SQL("{} WHERE CAST({} AS TEXT) ILIKE %s").format(
                select_sql, sql.Identifier(filter_col)
            )
            params.append(f"%{filter_val.strip()}%")

        select_sql = sql.SQL("{} ORDER BY 1;").format(select_sql)

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(select_sql, params)
                headers = [desc[0] for desc in cur.description]
                rows = cur.fetchall()
        return headers, rows

    def insert_row(self, table_name: str, values_by_col: dict[str, str]) -> str:
        columns = []
        placeholders = []
        params = []

        for col, raw_val in values_by_col.items():
            val = raw_val.strip()
            if val == "" or val.upper() == "NULL":
                continue
            columns.append(sql.Identifier(col))
            placeholders.append(sql.Placeholder())
            params.append(val)

        if not columns:
            raise ValueError("Заполните хотя бы одно поле для добавления записи.")

        stmt = sql.SQL("INSERT INTO public.{} ({}) VALUES ({}) RETURNING *;").format(
            sql.Identifier(table_name),
            sql.SQL(", ").join(columns),
            sql.SQL(", ").join(placeholders),
        )

        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt, params)
                    inserted = cur.fetchone()
        return f"Запись добавлена: {inserted}"

    def update_row(
        self,
        table_name: str,
        pk_col: str,
        pk_val: str,
        updates_by_col: dict[str, str],
    ) -> str:
        if not pk_val.strip():
            raise ValueError("Укажите значение первичного ключа (ID) для обновления.")

        set_parts = []
        params = []
        for col, raw_val in updates_by_col.items():
            if col == pk_col:
                continue
            val = raw_val.strip()
            if val == "":
                continue
            if val.upper() == "NULL":
                set_parts.append(sql.SQL("{} = NULL").format(sql.Identifier(col)))
            else:
                set_parts.append(sql.SQL("{} = %s").format(sql.Identifier(col)))
                params.append(val)

        if not set_parts:
            raise ValueError("Укажите хотя бы одно новое значение поля для обновления.")

        params.append(pk_val.strip())
        stmt = sql.SQL("UPDATE public.{} SET {} WHERE CAST({} AS TEXT) = %s;").format(
            sql.Identifier(table_name),
            sql.SQL(", ").join(set_parts),
            sql.Identifier(pk_col),
        )

        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt, params)
                    count = cur.rowcount

        if count == 0:
            raise ValueError("Запись с указанным ключом не найдена.")
        return f"Обновлено записей: {count}"

    def delete_row(self, table_name: str, key_col: str, key_val: str) -> str:
        if not key_val.strip():
            raise ValueError("Укажите значение ключа/поля для удаления записи.")

        stmt = sql.SQL("DELETE FROM public.{} WHERE CAST({} AS TEXT) = %s;").format(
            sql.Identifier(table_name),
            sql.Identifier(key_col),
        )

        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt, (key_val.strip(),))
                    count = cur.rowcount

        if count == 0:
            raise ValueError("Подходящих записей для удаления не найдено.")
        return f"Удалено записей: {count}"

    # --- Управление схемой таблиц (DDL в транзакции) ---
    def create_table(self, table_name: str, columns_sql_def: str) -> str:
        if not table_name.strip() or not columns_sql_def.strip():
            raise ValueError("Укажите имя таблицы и описание столбцов (например: id SERIAL PRIMARY KEY, name VARCHAR(100)).")

        stmt = sql.SQL("CREATE TABLE public.{} ({});").format(
            sql.Identifier(table_name.strip()),
            sql.SQL(columns_sql_def.strip()),
        )
        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt)
        return f'Таблица "{table_name.strip()}" успешно создана.'

    def drop_table(self, table_name: str, cascade: bool = False) -> str:
        if not table_name.strip():
            raise ValueError("Выберите таблицу для удаления.")

        cascade_sql = sql.SQL(" CASCADE") if cascade else sql.SQL("")
        stmt = sql.SQL("DROP TABLE public.{}{};").format(
            sql.Identifier(table_name.strip()),
            cascade_sql,
        )
        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt)
        return f'Таблица "{table_name.strip()}" удалена.'

    def add_column(self, table_name: str, col_name: str, col_type: str) -> str:
        if not col_name.strip() or not col_type.strip():
            raise ValueError("Укажите имя и тип нового столбца.")
        stmt = sql.SQL("ALTER TABLE public.{} ADD COLUMN {} {};").format(
            sql.Identifier(table_name),
            sql.Identifier(col_name.strip()),
            sql.SQL(col_type.strip()),
        )
        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt)
        return f'Столбец "{col_name.strip()}" добавлен в таблицу "{table_name}".'

    def alter_column_type(self, table_name: str, col_name: str, new_type: str) -> str:
        if not col_name.strip() or not new_type.strip():
            raise ValueError("Укажите столбец и новый тип данных.")
        stmt = sql.SQL(
            "ALTER TABLE public.{} ALTER COLUMN {} TYPE {} USING {}::{};"
        ).format(
            sql.Identifier(table_name),
            sql.Identifier(col_name),
            sql.SQL(new_type.strip()),
            sql.Identifier(col_name),
            sql.SQL(new_type.strip()),
        )
        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt)
        return f'Тип столбца "{col_name}" изменен на {new_type.strip()}.'

    def drop_column(self, table_name: str, col_name: str, cascade: bool = False) -> str:
        if not col_name.strip():
            raise ValueError("Выберите столбец для удаления.")
        cascade_sql = sql.SQL(" CASCADE") if cascade else sql.SQL("")
        stmt = sql.SQL("ALTER TABLE public.{} DROP COLUMN {}{};").format(
            sql.Identifier(table_name),
            sql.Identifier(col_name),
            cascade_sql,
        )
        with self.get_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(stmt)
        return f'Столбец "{col_name}" удален из таблицы "{table_name}".'

    # --- Выполнение произвольного/сохраненного SELECT-запроса ---
    def run_select_query(self, sql_text: str) -> tuple[list[str], list[tuple]]:
        cleaned = sql_text.strip()
        if not cleaned:
            raise ValueError("SQL-запрос пуст.")
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(cleaned)
                if cur.description is None:
                    return ["Результат"], [("Запрос выполнен",)]
                headers = [desc[0] for desc in cur.description]
                rows = cur.fetchall()
        return headers, rows

    # --- Резервное копирование и восстановление через pg_dump / psql ---
    def create_backup(self, target_file: Path | None = None) -> Path:
        from datetime import datetime

        if target_file is None:
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            target_file = Path(BACKUPS_DIR) / f"backup_{stamp}.sql"

        pg_dump = _resolve_pg_tool(PG_DUMP_PATH, "pg_dump")
        env = os.environ.copy()
        env["PGPASSWORD"] = self.cfg["password"]

        cmd = [
            pg_dump,
            "-h", self.cfg["host"],
            "-p", str(self.cfg["port"]),
            "-U", self.cfg["user"],
            "-d", self.cfg["dbname"],
            "--clean",
            "--if-exists",
            "-F", "p",
            "-f", str(target_file),
        ]

        res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            raise RuntimeError(f"Ошибка создания резервной копии:\n{res.stderr.strip()}")
        return Path(target_file)

    def restore_backup(self, backup_file: Path) -> str:
        path = Path(backup_file)
        if not path.exists():
            raise FileNotFoundError(f"Файл резервной копии не найден: {path}")

        psql = _resolve_pg_tool(PSQL_PATH, "psql")
        env = os.environ.copy()
        env["PGPASSWORD"] = self.cfg["password"]

        cmd = [
            psql,
            "-h", self.cfg["host"],
            "-p", str(self.cfg["port"]),
            "-U", self.cfg["user"],
            "-d", self.cfg["dbname"],
            "-v", "ON_ERROR_STOP=1",
            "-f", str(path),
        ]

        res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            raise RuntimeError(f"Ошибка восстановления из резервной копии:\n{res.stderr.strip()}")
        return f"База данных успешно восстановлена из файла: {path.name}"