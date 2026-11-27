"""PostgreSQL access layer for the Pool teaching application."""
from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql

from config import BACKUPS_DIR, DB_CONFIG, PG_DUMP_PATH, PSQL_PATH


_CONSTRAINT_MESSAGES = {
    "23503": "Нарушение внешнего ключа: связанная запись не найдена или на эту запись ссылаются другие данные.",
    "23514": "Нарушено ограничение CHECK: проверьте допустимый диапазон/формат значения.",
    "23502": "Не заполнено обязательное поле (NOT NULL).",
    "23505": "Нарушено ограничение уникальности: такая запись уже существует.",
}


def _friendly_db_error(exc: psycopg.Error) -> str:
    state = getattr(exc, "sqlstate", None)
    message = _CONSTRAINT_MESSAGES.get(state, "Ошибка PostgreSQL.")
    constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
    detail = getattr(getattr(exc, "diag", None), "message_detail", None)
    suffix = f" Ограничение: {constraint}." if constraint else ""
    if detail:
        suffix += f" {detail}"
    if state not in _CONSTRAINT_MESSAGES:
        suffix += f" {exc}"
    return message + suffix


def _resolve_pg_tool(configured_path: str, exe_name: str) -> str:
    if configured_path and configured_path != exe_name and Path(configured_path).is_file():
        return configured_path
    candidates = [Path(rf"C:\Program Files\PostgreSQL\18\bin\{exe_name}.exe")]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return configured_path or exe_name


class DatabaseManager:
    def __init__(self, db_config: dict | None = None):
        self.cfg = db_config or DB_CONFIG

    def get_connection(self):
        return psycopg.connect(**self.cfg)

    def _write(self, statement, params=(), *, fetch=False) -> tuple[int, list | None]:
        """Run one write in a transaction; explicitly reset failed connections."""
        try:
            with self.get_connection() as conn:
                try:
                    with conn.cursor() as cur:
                        cur.execute(statement, params)
                        count = cur.rowcount
                        rows = cur.fetchall() if fetch and cur.description else None
                    conn.commit()
                    return count, rows
                except psycopg.Error:
                    conn.rollback()
                    raise
        except psycopg.Error as exc:
            raise ValueError(_friendly_db_error(exc)) from exc

    def test_connection(self) -> tuple[bool, str]:
        try:
            with self.get_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT version()")
                version = cur.fetchone()[0]
            return True, f"Подключение успешно ({version.split(',')[0]})"
        except psycopg.Error as exc:
            return False, f"Ошибка подключения: {_friendly_db_error(exc)}"

    def list_tables(self) -> list[str]:
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT table_name FROM information_schema.tables
                WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY table_name""")
            return [row[0] for row in cur.fetchall()]

    def get_columns(self, table_name: str) -> list[dict]:
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT column_name, data_type, is_nullable, column_default
                FROM information_schema.columns WHERE table_schema='public' AND table_name=%s
                ORDER BY ordinal_position""", (table_name,))
            return [dict(name=r[0], type=r[1], nullable=r[2], default=r[3]) for r in cur.fetchall()]

    def fetch_table(self, table_name: str, filter_col: str | None = None,
                    filter_val: str | None = None) -> tuple[list[str], list[tuple]]:
        cols = self.get_columns(table_name)
        if not cols:
            return [], []
        stmt = sql.SQL("SELECT * FROM public.{}").format(sql.Identifier(table_name))
        params = []
        if filter_col and filter_val is not None and filter_val.strip():
            if filter_col not in {c["name"] for c in cols}:
                raise ValueError("Неизвестный столбец фильтра.")
            stmt += sql.SQL(" WHERE CAST({} AS TEXT) ILIKE %s").format(sql.Identifier(filter_col))
            params.append(f"%{filter_val.strip()}%")
        stmt += sql.SQL(" ORDER BY 1")
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute(stmt, params)
            return [d.name for d in cur.description], cur.fetchall()

    def insert_row(self, table_name: str, values_by_col: dict[str, object]) -> str:
        valid = {c["name"] for c in self.get_columns(table_name)}
        pairs = [(k, v) for k, v in values_by_col.items() if k in valid and v is not None]
        if not pairs:
            stmt = sql.SQL("INSERT INTO public.{} DEFAULT VALUES").format(sql.Identifier(table_name))
            count, _ = self._write(stmt)
        else:
            stmt = sql.SQL("INSERT INTO public.{} ({}) VALUES ({})").format(
                sql.Identifier(table_name), sql.SQL(", ").join(sql.Identifier(k) for k, _ in pairs),
                sql.SQL(", ").join(sql.Placeholder() for _ in pairs))
            count, _ = self._write(stmt, tuple(v for _, v in pairs))
        return f"Добавлено записей: {count}"

    def update_row(self, table_name: str, pk_col: str, pk_val: object,
                   updates_by_col: dict[str, object]) -> str:
        valid = {c["name"] for c in self.get_columns(table_name)}
        if pk_col not in valid:
            raise ValueError("Выбранный столбец ключа не существует.")
        pairs = [(k, v) for k, v in updates_by_col.items() if k in valid and k != pk_col]
        if not pairs:
            raise ValueError("Нет полей для изменения.")
        stmt = sql.SQL("UPDATE public.{} SET {} WHERE CAST({} AS TEXT) = %s").format(
            sql.Identifier(table_name),
            sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k, _ in pairs),
            sql.Identifier(pk_col))
        count, _ = self._write(stmt, tuple(v for _, v in pairs) + (str(pk_val),))
        if count == 0:
            raise ValueError("Запись с выбранным ключом не найдена.")
        return f"Обновлено записей: {count}"

    def delete_row(self, table_name: str, key_col: str, key_val: object) -> str:
        valid = {c["name"] for c in self.get_columns(table_name)}
        if key_col not in valid:
            raise ValueError("Выбранный столбец ключа не существует.")
        stmt = sql.SQL("DELETE FROM public.{} WHERE CAST({} AS TEXT) = %s").format(
            sql.Identifier(table_name), sql.Identifier(key_col))
        count, _ = self._write(stmt, (str(key_val),))
        if count == 0:
            raise ValueError("Подходящих записей для удаления не найдено.")
        return f"Удалено записей: {count}"

    # DDL methods are intentionally explicit: identifiers are quoted; type/definition
    # fragments are SQL entered by the operator and are intended for this teaching UI.
    def create_table(self, table_name: str, columns_sql_def: str) -> str:
        if not table_name.strip() or not columns_sql_def.strip():
            raise ValueError("Укажите имя таблицы и описание столбцов.")
        stmt = sql.SQL("CREATE TABLE public.{} ({})").format(sql.Identifier(table_name.strip()), sql.SQL(columns_sql_def.strip()))
        self._write(stmt)
        return f'Таблица "{table_name.strip()}" создана.'

    def drop_table(self, table_name: str, cascade: bool = False) -> str:
        stmt = sql.SQL("DROP TABLE public.{}{}").format(sql.Identifier(table_name), sql.SQL(" CASCADE" if cascade else ""))
        self._write(stmt)
        return f'Таблица "{table_name}" удалена.'

    def add_column(self, table_name: str, col_name: str, col_type: str) -> str:
        stmt = sql.SQL("ALTER TABLE public.{} ADD COLUMN {} {}").format(sql.Identifier(table_name), sql.Identifier(col_name), sql.SQL(col_type))
        self._write(stmt)
        return f'Столбец "{col_name}" добавлен.'

    def alter_column_type(self, table_name: str, col_name: str, new_type: str) -> str:
        stmt = sql.SQL("ALTER TABLE public.{} ALTER COLUMN {} TYPE {} USING {}::{}").format(
            sql.Identifier(table_name), sql.Identifier(col_name), sql.SQL(new_type), sql.Identifier(col_name), sql.SQL(new_type))
        self._write(stmt)
        return f'Тип столбца "{col_name}" изменен на {new_type}.'

    def drop_column(self, table_name: str, col_name: str, cascade: bool = False) -> str:
        stmt = sql.SQL("ALTER TABLE public.{} DROP COLUMN {}{}").format(
            sql.Identifier(table_name), sql.Identifier(col_name), sql.SQL(" CASCADE" if cascade else ""))
        self._write(stmt)
        return f'Столбец "{col_name}" удален.'

    def run_select_query(self, sql_text: str) -> tuple[list[str], list[tuple]]:
        if not sql_text.strip():
            raise ValueError("SQL-запрос пуст.")
        try:
            with self.get_connection() as conn, conn.cursor() as cur:
                cur.execute(sql_text)
                if cur.description is None:
                    conn.commit()
                    return ["Статус"], [(f"Выполнено, затронуто строк: {cur.rowcount}",)]
                return [d.name for d in cur.description], cur.fetchall()
        except psycopg.Error as exc:
            raise ValueError(_friendly_db_error(exc)) from exc

    def create_backup(self, target_file: Path | None = None) -> Path:
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        target_file = target_file or BACKUPS_DIR / f"backup_{datetime.now():%Y-%m-%d_%H-%M-%S}.sql"
        env = os.environ.copy()
        env["PGPASSWORD"] = self.cfg["password"]
        cmd = [_resolve_pg_tool(PG_DUMP_PATH, "pg_dump"), "-h", self.cfg["host"], "-p", str(self.cfg["port"]),
               "-U", self.cfg["user"], "-d", self.cfg["dbname"], "--clean", "--if-exists", "-F", "p", "-f", str(target_file)]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            raise RuntimeError(f"Ошибка pg_dump: {result.stderr.strip()}")
        return Path(target_file)

    def restore_backup(self, backup_file: Path) -> str:
        path = Path(backup_file)
        if not path.is_file():
            raise FileNotFoundError(f"Файл не найден: {path}")
        env = os.environ.copy()
        env["PGPASSWORD"] = self.cfg["password"]
        cmd = [_resolve_pg_tool(PSQL_PATH, "psql"), "-h", self.cfg["host"], "-p", str(self.cfg["port"]),
               "-U", self.cfg["user"], "-d", self.cfg["dbname"], "-v", "ON_ERROR_STOP=1", "-f", str(path)]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            raise RuntimeError(f"Ошибка psql: {result.stderr.strip()}")
        return f"База восстановлена из файла: {path}"
