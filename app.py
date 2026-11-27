# app.py
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from config import BACKUPS_DIR, DB_CONFIG
from db_manager import DatabaseManager
from exporter import export_all_tables_to_xlsx, export_result_to_xlsx
from queries_store import load_all_queries, save_custom_query


class PoolApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('АИС «Бассейн» — Лабораторная работа №7-8')
        self.geometry("1120x740")
        self.minsize(960, 620)

        self.db = DatabaseManager(DB_CONFIG)
        self.current_table_headers: list[str] = []
        self.current_table_rows: list[tuple] = []
        self.current_query_headers: list[str] = []
        self.current_query_rows: list[tuple] = []
        self.queries_list: list[dict] = []

        self._build_ui()
        self._check_connection_and_refresh()

    def _build_ui(self):
        top_bar = ttk.Frame(self, padding=(10, 6))
        top_bar.pack(fill=tk.X)

        self.status_var = tk.StringVar(value="Проверка подключения к PostgreSQL...")
        ttk.Label(top_bar, textvariable=self.status_var).pack(side=tk.LEFT)

        ttk.Button(top_bar, text="Обновить список таблиц", command=self._refresh_tables).pack(
            side=tk.RIGHT, padx=(6, 0)
        )
        ttk.Button(top_bar, text="Проверить БД", command=self._check_connection_and_refresh).pack(
            side=tk.RIGHT
        )

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        self.tab_data = ttk.Frame(self.notebook, padding=10)
        self.tab_schema = ttk.Frame(self.notebook, padding=10)
        self.tab_queries = ttk.Frame(self.notebook, padding=10)
        self.tab_backup = ttk.Frame(self.notebook, padding=10)

        self.notebook.add(self.tab_data, text="Таблицы и данные (CRUD)")
        self.notebook.add(self.tab_schema, text="Структура БД (DDL)")
        self.notebook.add(self.tab_queries, text="Запросы ЛР5-ЛР6 и сохранение")
        self.notebook.add(self.tab_backup, text="Резервное копирование и Excel")

        self._build_data_tab()
        self._build_schema_tab()
        self._build_queries_tab()
        self._build_backup_tab()

    def _populate_treeview(self, tree: ttk.Treeview, headers: list[str], rows: list[tuple]):
        tree.delete(*tree.get_children())
        tree["columns"] = headers
        tree["show"] = "headings"
        for col in headers:
            tree.heading(col, text=col)
            tree.column(col, width=140, anchor=tk.W)
        for row in rows:
            tree.insert("", tk.END, values=["" if v is None else str(v) for v in row])

    def _check_connection_and_refresh(self):
        ok, msg = self.db.test_connection()
        self.status_var.set(f"БД: {DB_CONFIG['dbname']} | {msg}")
        if ok:
            self._refresh_tables()
            self._refresh_queries_combo()
        else:
            messagebox.showerror("Ошибка подключения", msg)

    def _refresh_tables(self):
        try:
            tables = self.db.list_tables()
        except Exception as exc:
            messagebox.showerror("Ошибка", f"Не удалось получить список таблиц:\n{exc}")
            return

        for combo in (self.data_table_combo, self.schema_table_combo):
            current_val = combo.get()
            combo["values"] = tables
            if current_val in tables:
                combo.set(current_val)
            elif tables:
                combo.current(0)

        if tables:
            self._on_data_table_selected()
            self._on_schema_table_selected()

    # ==================== ВКЛАДКА 1: ТАБЛИЦЫ И ДАННЫЕ ====================
    def _build_data_tab(self):
        ctrl = ttk.LabelFrame(self.tab_data, text="Выбор таблицы и фильтрация", padding=8)
        ctrl.pack(fill=tk.X)

        ttk.Label(ctrl, text="Таблица:").grid(row=0, column=0, sticky=tk.W, padx=(0, 4))
        self.data_table_combo = ttk.Combobox(ctrl, state="readonly", width=26)
        self.data_table_combo.grid(row=0, column=1, padx=(0, 8))
        self.data_table_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_data_table_selected())

        ttk.Button(ctrl, text="Загрузить / Сбросить фильтр", command=self._load_table_data).grid(
            row=0, column=2, padx=(0, 14)
        )
        ttk.Button(ctrl, text="Экспорт таблицы в .xlsx", command=self._export_current_table).grid(
            row=0, column=3
        )

        ttk.Label(ctrl, text="Фильтр по полю:").grid(row=1, column=0, sticky=tk.W, padx=(0, 4), pady=(6, 0))
        self.filter_col_combo = ttk.Combobox(ctrl, state="readonly", width=26)
        self.filter_col_combo.grid(row=1, column=1, padx=(0, 8), pady=(6, 0))

        self.filter_val_entry = ttk.Entry(ctrl, width=28)
        self.filter_val_entry.grid(row=1, column=2, padx=(0, 8), pady=(6, 0))

        ttk.Button(ctrl, text="Применить фильтр", command=self._apply_table_filter).grid(
            row=1, column=3, pady=(6, 0)
        )

        # Таблица результатов
        tree_frame = ttk.Frame(self.tab_data)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=8)

        self.data_tree = ttk.Treeview(tree_frame, height=11)
        vsb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.data_tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.data_tree.xview)
        self.data_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self.data_tree.grid(row=0, column=0, sticky=tk.NSEW)
        vsb.grid(row=0, column=1, sticky=tk.NS)
        hsb.grid(row=1, column=0, sticky=tk.EW)
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        # Блок CRUD-операций (Добавить / Обновить / Удалить)
        crud_box = ttk.LabelFrame(
            self.tab_data,
            text="Добавление, обновление и удаление записей (вводите значения через запятую в порядке полей, кроме авто-ID при добавлении)",
            padding=8,
        )
        crud_box.pack(fill=tk.X)

        self.cols_hint_var = tk.StringVar(value="Поля таблицы: —")
        ttk.Label(crud_box, textvariable=self.cols_hint_var).grid(
            row=0, column=0, columnspan=4, sticky=tk.W, pady=(0, 6)
        )

        ttk.Label(crud_box, text="Значения полей:").grid(row=1, column=0, sticky=tk.W, padx=(0, 4))
        self.crud_values_entry = ttk.Entry(crud_box, width=65)
        self.crud_values_entry.grid(row=1, column=1, columnspan=2, sticky=tk.EW, padx=(0, 8))
        ttk.Button(crud_box, text="Добавить запись", command=self._crud_insert).grid(row=1, column=3)

        ttk.Label(crud_box, text="Поле ключа / ID:").grid(
            row=2, column=0, sticky=tk.W, padx=(0, 4), pady=(6, 0)
        )
        self.key_col_combo = ttk.Combobox(crud_box, state="readonly", width=22)
        self.key_col_combo.grid(row=2, column=1, sticky=tk.W, padx=(0, 8), pady=(6, 0))

        self.key_val_entry = ttk.Entry(crud_box, width=35)
        self.key_val_entry.grid(row=2, column=2, sticky=tk.W, padx=(0, 8), pady=(6, 0))

        btn_del_upd = ttk.Frame(crud_box)
        btn_del_upd.grid(row=2, column=3, sticky=tk.E, pady=(6, 0))
        ttk.Button(btn_del_upd, text="Обновить по ключу", command=self._crud_update).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(btn_del_upd, text="Удалить по ключу", command=self._crud_delete).pack(side=tk.LEFT)

        crud_box.columnconfigure(2, weight=1)

    def _on_data_table_selected(self):
        table_name = self.data_table_combo.get()
        if not table_name:
            return
        try:
            cols = self.db.get_columns(table_name)
        except Exception as exc:
            messagebox.showerror("Ошибка", f"Не удалось прочитать структуру таблицы:\n{exc}")
            return

        col_names = [c["name"] for c in cols]
        self.filter_col_combo["values"] = col_names
        if col_names:
            self.filter_col_combo.current(0)

        self.key_col_combo["values"] = col_names
        if col_names:
            self.key_col_combo.current(0)

        self.cols_hint_var.set("Поля таблицы: " + ", ".join(f"{c['name']} ({c['type']})" for c in cols))
        self.filter_val_entry.delete(0, tk.END)
        self._load_table_data()

    def _load_table_data(self, filter_col: str | None = None, filter_val: str | None = None):
        table_name = self.data_table_combo.get()
        if not table_name:
            return
        try:
            headers, rows = self.db.fetch_table(table_name, filter_col, filter_val)
            self.current_table_headers = headers
            self.current_table_rows = rows
            self._populate_treeview(self.data_tree, headers, rows)
        except Exception as exc:
            messagebox.showerror("Ошибка запроса", str(exc))

    def _apply_table_filter(self):
        col = self.filter_col_combo.get()
        val = self.filter_val_entry.get()
        self._load_table_data(col, val)

    def _parse_csv_values(self, raw_text: str) -> list[str]:
        return [part.strip() for part in raw_text.split(",")]

    def _crud_insert(self):
        table_name = self.data_table_combo.get()
        if not table_name:
            return
        try:
            cols = self.db.get_columns(table_name)
            raw_vals = self._parse_csv_values(self.crud_values_entry.get())
            if not raw_vals or (len(raw_vals) == 1 and raw_vals[0] == ""):
                raise ValueError("Введите значения полей через запятую.")

            # Если первое поле — серийный/автоинкрементный ID и пользователь ввел ровно столько значений,
            # сколько полей без первого, подставляем их со второго столбца.
            non_id_cols = [c["name"] for c in cols[1:]] if len(cols) > 1 else [c["name"] for c in cols]
            target_cols = non_id_cols if len(raw_vals) == len(non_id_cols) else [c["name"] for c in cols]

            values_map = {col: raw_vals[i] for i, col in enumerate(target_cols) if i < len(raw_vals)}
            msg = self.db.insert_row(table_name, values_map)
            messagebox.showinfo("Успех", msg)
            self.crud_values_entry.delete(0, tk.END)
            self._load_table_data()
        except Exception as exc:
            messagebox.showerror("Ошибка добавления", str(exc))

    def _crud_update(self):
        table_name = self.data_table_combo.get()
        key_col = self.key_col_combo.get()
        key_val = self.key_val_entry.get()
        if not table_name or not key_col:
            return
        try:
            cols = [c["name"] for c in self.db.get_columns(table_name)]
            raw_vals = self._parse_csv_values(self.crud_values_entry.get())
            updates_map = {cols[i]: raw_vals[i] for i in range(min(len(cols), len(raw_vals)))}
            msg = self.db.update_row(table_name, key_col, key_val, updates_map)
            messagebox.showinfo("Успех", msg)
            self._load_table_data()
        except Exception as exc:
            messagebox.showerror("Ошибка обновления", str(exc))

    def _crud_delete(self):
        table_name = self.data_table_combo.get()
        key_col = self.key_col_combo.get()
        key_val = self.key_val_entry.get()
        if not table_name or not key_col:
            return
        try:
            msg = self.db.delete_row(table_name, key_col, key_val)
            messagebox.showinfo("Успех", msg)
            self.key_val_entry.delete(0, tk.END)
            self._load_table_data()
        except Exception as exc:
            messagebox.showerror("Ошибка удаления", str(exc))

    def _export_current_table(self):
        table_name = self.data_table_combo.get()
        if not table_name:
            return
        try:
            if not self.current_table_headers and not self.current_table_rows:
                self._load_table_data()
            out = export_result_to_xlsx(
                self.current_table_headers,
                self.current_table_rows,
                prefix=f"table_{table_name}",
                sheet_name=table_name,
            )
            messagebox.showinfo("Экспорт выполнен", f"Таблица сохранена в файл:\n{out}")
        except Exception as exc:
            messagebox.showerror("Ошибка экспорта", str(exc))

    # ==================== ВКЛАДКА 2: СТРУКТУРА БД (DDL) ====================
    def _build_schema_tab(self):
        create_box = ttk.LabelFrame(self.tab_schema, text="Создание новой таблицы", padding=8)
        create_box.pack(fill=tk.X)

        ttk.Label(create_box, text="Имя таблицы:").grid(row=0, column=0, sticky=tk.W, padx=(0, 4))
        self.new_table_name = ttk.Entry(create_box, width=24)
        self.new_table_name.grid(row=0, column=1, padx=(0, 12))

        ttk.Label(create_box, text="Описание столбцов (SQL):").grid(row=0, column=2, sticky=tk.W, padx=(0, 4))
        self.new_table_cols = ttk.Entry(create_box, width=48)
        self.new_table_cols.insert(0, "id SERIAL PRIMARY KEY, описание VARCHAR(150), сумма NUMERIC(10,2)")
        self.new_table_cols.grid(row=0, column=3, sticky=tk.EW, padx=(0, 8))

        ttk.Button(create_box, text="Создать таблицу", command=self._ddl_create_table).grid(row=0, column=4)
        create_box.columnconfigure(3, weight=1)

        manage_box = ttk.LabelFrame(
            self.tab_schema,
            text="Работа с существующей таблицей (добавление, изменение типа, удаление полей и таблицы)",
            padding=8,
        )
        manage_box.pack(fill=tk.X, pady=10)

        ttk.Label(manage_box, text="Таблица:").grid(row=0, column=0, sticky=tk.W, padx=(0, 4))
        self.schema_table_combo = ttk.Combobox(manage_box, state="readonly", width=26)
        self.schema_table_combo.grid(row=0, column=1, sticky=tk.W, padx=(0, 8))
        self.schema_table_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_schema_table_selected())

        self.cascade_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(manage_box, text="CASCADE", variable=self.cascade_var).grid(row=0, column=2, sticky=tk.W)
        ttk.Button(manage_box, text="Удалить таблицу", command=self._ddl_drop_table).grid(row=0, column=3, padx=6)

        ttk.Label(manage_box, text="Новый столбец:").grid(row=1, column=0, sticky=tk.W, padx=(0, 4), pady=(8, 0))
        self.add_col_name = ttk.Entry(manage_box, width=26)
        self.add_col_name.grid(row=1, column=1, sticky=tk.W, padx=(0, 8), pady=(8, 0))

        self.add_col_type = ttk.Entry(manage_box, width=26)
        self.add_col_type.insert(0, "VARCHAR(100)")
        self.add_col_type.grid(row=1, column=2, sticky=tk.W, padx=(0, 8), pady=(8, 0))

        ttk.Button(manage_box, text="Добавить поле", command=self._ddl_add_column).grid(
            row=1, column=3, padx=6, pady=(8, 0)
        )

        ttk.Label(manage_box, text="Существующий столбец:").grid(
            row=2, column=0, sticky=tk.W, padx=(0, 4), pady=(8, 0)
        )
        self.schema_col_combo = ttk.Combobox(manage_box, state="readonly", width=26)
        self.schema_col_combo.grid(row=2, column=1, sticky=tk.W, padx=(0, 8), pady=(8, 0))

        self.alter_col_type = ttk.Entry(manage_box, width=26)
        self.alter_col_type.insert(0, "TEXT")
        self.alter_col_type.grid(row=2, column=2, sticky=tk.W, padx=(0, 8), pady=(8, 0))

        btn_col_actions = ttk.Frame(manage_box)
        btn_col_actions.grid(row=2, column=3, sticky=tk.W, padx=6, pady=(8, 0))
        ttk.Button(btn_col_actions, text="Изменить тип", command=self._ddl_alter_column).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(btn_col_actions, text="Удалить поле", command=self._ddl_drop_column).pack(side=tk.LEFT)

        info_box = ttk.LabelFrame(self.tab_schema, text="Текущие поля выбранной таблицы", padding=8)
        info_box.pack(fill=tk.BOTH, expand=True)
        self.schema_cols_text = tk.Text(info_box, height=10, state=tk.DISABLED)
        self.schema_cols_text.pack(fill=tk.BOTH, expand=True)

    def _on_schema_table_selected(self):
        table_name = self.schema_table_combo.get()
        if not table_name:
            return
        try:
            cols = self.db.get_columns(table_name)
        except Exception as exc:
            messagebox.showerror("Ошибка", str(exc))
            return

        col_names = [c["name"] for c in cols]
        self.schema_col_combo["values"] = col_names
        if col_names:
            self.schema_col_combo.current(0)

        lines = [
            f"{c['name']} | тип: {c['type']} | nullable: {c['nullable']} | default: {c['default']}"
            for c in cols
        ]
        self.schema_cols_text.configure(state=tk.NORMAL)
        self.schema_cols_text.delete("1.0", tk.END)
        self.schema_cols_text.insert("1.0", "\n".join(lines) if lines else "Нет столбцов")
        self.schema_cols_text.configure(state=tk.DISABLED)

    def _ddl_create_table(self):
        try:
            msg = self.db.create_table(self.new_table_name.get(), self.new_table_cols.get())
            messagebox.showinfo("Успех", msg)
            self.new_table_name.delete(0, tk.END)
            self._refresh_tables()
        except Exception as exc:
            messagebox.showerror("Ошибка DDL", str(exc))

    def _ddl_drop_table(self):
        table_name = self.schema_table_combo.get()
        if not table_name:
            return
        if not messagebox.askyesno("Подтверждение", f'Удалить таблицу "{table_name}"?'):
            return
        try:
            msg = self.db.drop_table(table_name, cascade=self.cascade_var.get())
            messagebox.showinfo("Успех", msg)
            self._refresh_tables()
        except Exception as exc:
            messagebox.showerror("Ошибка DDL", str(exc))

    def _ddl_add_column(self):
        table_name = self.schema_table_combo.get()
        if not table_name:
            return
        try:
            msg = self.db.add_column(table_name, self.add_col_name.get(), self.add_col_type.get())
            messagebox.showinfo("Успех", msg)
            self.add_col_name.delete(0, tk.END)
            self._on_schema_table_selected()
            self._on_data_table_selected()
        except Exception as exc:
            messagebox.showerror("Ошибка DDL", str(exc))

    def _ddl_alter_column(self):
        table_name = self.schema_table_combo.get()
        col_name = self.schema_col_combo.get()
        if not table_name or not col_name:
            return
        try:
            msg = self.db.alter_column_type(table_name, col_name, self.alter_col_type.get())
            messagebox.showinfo("Успех", msg)
            self._on_schema_table_selected()
            self._on_data_table_selected()
        except Exception as exc:
            messagebox.showerror("Ошибка DDL", str(exc))

    def _ddl_drop_column(self):
        table_name = self.schema_table_combo.get()
        col_name = self.schema_col_combo.get()
        if not table_name or not col_name:
            return
        if not messagebox.askyesno("Подтверждение", f'Удалить столбец "{col_name}" из "{table_name}"?'):
            return
        try:
            msg = self.db.drop_column(table_name, col_name, cascade=self.cascade_var.get())
            messagebox.showinfo("Успех", msg)
            self._on_schema_table_selected()
            self._on_data_table_selected()
        except Exception as exc:
            messagebox.showerror("Ошибка DDL", str(exc))

    # ==================== ВКЛАДКА 3: ЗАПРОСЫ ЛР5-ЛР6 И СОХРАНЕНИЕ ====================
    def _build_queries_tab(self):
        # Для ЛР5 и ЛР6 используется только готовый выпадающий список (без ручного ввода SQL)
        preset_box = ttk.LabelFrame(
            self.tab_queries,
            text="Готовые запросы из ЛР №5, ЛР №6 и сохраненные запросы (выбор без ввода SQL)",
            padding=8,
        )
        preset_box.pack(fill=tk.X)

        self.query_combo = ttk.Combobox(preset_box, state="readonly", width=78)
        self.query_combo.grid(row=0, column=0, padx=(0, 8), sticky=tk.EW)
        self.query_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_query_selected())

        ttk.Button(preset_box, text="Выполнить выбранный запрос", command=self._run_selected_query).grid(
            row=0, column=1, padx=(0, 6)
        )
        ttk.Button(preset_box, text="Экспорт результата в .xlsx", command=self._export_query_result).grid(
            row=0, column=2
        )
        preset_box.columnconfigure(0, weight=1)

        self.selected_sql_preview = tk.Text(preset_box, height=4, state=tk.DISABLED)
        self.selected_sql_preview.grid(row=1, column=0, columnspan=3, sticky=tk.EW, pady=(8, 0))

        q_tree_frame = ttk.Frame(self.tab_queries)
        q_tree_frame.pack(fill=tk.BOTH, expand=True, pady=8)

        self.query_tree = ttk.Treeview(q_tree_frame, height=9)
        q_vsb = ttk.Scrollbar(q_tree_frame, orient=tk.VERTICAL, command=self.query_tree.yview)
        q_hsb = ttk.Scrollbar(q_tree_frame, orient=tk.HORIZONTAL, command=self.query_tree.xview)
        self.query_tree.configure(yscrollcommand=q_vsb.set, xscrollcommand=q_hsb.set)

        self.query_tree.grid(row=0, column=0, sticky=tk.NSEW)
        q_vsb.grid(row=0, column=1, sticky=tk.NS)
        q_hsb.grid(row=1, column=0, sticky=tk.EW)
        q_tree_frame.rowconfigure(0, weight=1)
        q_tree_frame.columnconfigure(0, weight=1)

        # Создание и сохранение нового пользовательского запроса
        custom_box = ttk.LabelFrame(
            self.tab_queries, text="Создание и сохранение нового запроса для последующего использования", padding=8
        )
        custom_box.pack(fill=tk.X)

        ttk.Label(custom_box, text="Название запроса:").grid(row=0, column=0, sticky=tk.W, padx=(0, 4))
        self.custom_title_entry = ttk.Entry(custom_box, width=42)
        self.custom_title_entry.grid(row=0, column=1, sticky=tk.W, padx=(0, 8))

        ttk.Button(custom_box, text="Выполнить и сохранить", command=self._run_and_save_custom_query).grid(
            row=0, column=2, sticky=tk.E
        )

        self.custom_sql_text = tk.Text(custom_box, height=3)
        self.custom_sql_text.grid(row=1, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0))
        custom_box.columnconfigure(1, weight=1)

    def _refresh_queries_combo(self):
        self.queries_list = load_all_queries()
        labels = [f"[{q['lab']}] {q['title']}" for q in self.queries_list]
        self.query_combo["values"] = labels
        if labels:
            self.query_combo.current(0)
            self._on_query_selected()

    def _on_query_selected(self):
        idx = self.query_combo.current()
        if idx < 0 or idx >= len(self.queries_list):
            return
        sql_text = self.queries_list[idx]["sql"]
        self.selected_sql_preview.configure(state=tk.NORMAL)
        self.selected_sql_preview.delete("1.0", tk.END)
        self.selected_sql_preview.insert("1.0", sql_text)
        self.selected_sql_preview.configure(state=tk.DISABLED)

    def _run_selected_query(self):
        idx = self.query_combo.current()
        if idx < 0 or idx >= len(self.queries_list):
            return
        sql_text = self.queries_list[idx]["sql"]
        try:
            headers, rows = self.db.run_select_query(sql_text)
            self.current_query_headers = headers
            self.current_query_rows = rows
            self._populate_treeview(self.query_tree, headers, rows)
        except Exception as exc:
            messagebox.showerror("Ошибка выполнения запроса", str(exc))

    def _run_and_save_custom_query(self):
        title = self.custom_title_entry.get().strip()
        sql_text = self.custom_sql_text.get("1.0", tk.END).strip()
        if not title or not sql_text:
            messagebox.showwarning("Недостаточно данных", "Введите название и текст SQL-запроса.")
            return
        try:
            headers, rows = self.db.run_select_query(sql_text)
            self.current_query_headers = headers
            self.current_query_rows = rows
            self._populate_treeview(self.query_tree, headers, rows)

            save_custom_query(title=title, sql=sql_text, lab="Новый запрос")
            self._refresh_queries_combo()
            self.custom_title_entry.delete(0, tk.END)
            self.custom_sql_text.delete("1.0", tk.END)
            messagebox.showinfo("Сохранено", f'Запрос "{title}" выполнен и сохранен в список.')
        except Exception as exc:
            messagebox.showerror("Ошибка", str(exc))

    def _export_query_result(self):
        if not self.current_query_headers and not self.current_query_rows:
            messagebox.showwarning("Нет данных", "Сначала выполните запрос.")
            return
        try:
            out = export_result_to_xlsx(
                self.current_query_headers,
                self.current_query_rows,
                prefix="query_result",
                sheet_name="QueryResult",
            )
            messagebox.showinfo("Экспорт выполнен", f"Результат запроса сохранен в файл:\n{out}")
        except Exception as exc:
            messagebox.showerror("Ошибка экспорта", str(exc))

    # ==================== ВКЛАДКА 4: РЕЗЕРВНОЕ КОПИРОВАНИЕ И EXCEL ====================
    def _build_backup_tab(self):
        box = ttk.LabelFrame(
            self.tab_backup,
            text="Резервное копирование, восстановление БД и выгрузка всех таблиц в Excel",
            padding=12,
        )
        box.pack(fill=tk.BOTH, expand=True)

        ttk.Button(
            box,
            text="Создать резервную копию БД (.sql через pg_dump)",
            command=self._do_backup,
        ).pack(anchor=tk.W, pady=(0, 8))

        ttk.Button(
            box,
            text="Восстановить БД из файла резервной копии (.sql через psql)",
            command=self._do_restore,
        ).pack(anchor=tk.W, pady=(0, 8))

        ttk.Button(
            box,
            text="Экспортировать все таблицы БД в единый файл .xlsx",
            command=self._do_export_all_tables,
        ).pack(anchor=tk.W, pady=(0, 14))

        self.backup_log = tk.Text(box, height=16, state=tk.DISABLED)
        self.backup_log.pack(fill=tk.BOTH, expand=True)

    def _append_backup_log(self, text: str):
        self.backup_log.configure(state=tk.NORMAL)
        self.backup_log.insert(tk.END, text + "\n")
        self.backup_log.see(tk.END)
        self.backup_log.configure(state=tk.DISABLED)

    def _do_backup(self):
        try:
            path = self.db.create_backup()
            msg = f"Резервная копия создана: {path}"
            self._append_backup_log(msg)
            messagebox.showinfo("Бэкап создан", msg)
        except Exception as exc:
            self._append_backup_log(f"ОШИБКА: {exc}")
            messagebox.showerror("Ошибка резервного копирования", str(exc))

    def _do_restore(self):
        file_str = filedialog.askopenfilename(
            title="Выберите файл резервной копии (.sql)",
            initialdir=str(BACKUPS_DIR),
            filetypes=[("SQL backup files", "*.sql"), ("All files", "*.*")],
        )
        if not file_str:
            return
        if not messagebox.askyesno(
            "Подтверждение восстановления",
            f"Восстановить базу данных из файла:\n{file_str}\n\nТекущие данные могут быть перезаписаны.",
        ):
            return
        try:
            msg = self.db.restore_backup(Path(file_str))
            self._append_backup_log(msg)
            self._refresh_tables()
            messagebox.showinfo("Восстановление завершено", msg)
        except Exception as exc:
            self._append_backup_log(f"ОШИБКА: {exc}")
            messagebox.showerror("Ошибка восстановления", str(exc))

    def _do_export_all_tables(self):
        try:
            tables = self.db.list_tables()
            all_data = {}
            for t in tables:
                all_data[t] = self.db.fetch_table(t)
            out = export_all_tables_to_xlsx(all_data)
            msg = f"Все таблицы ({len(tables)}) экспортированы в файл: {out}"
            self._append_backup_log(msg)
            messagebox.showinfo("Экспорт завершен", msg)
        except Exception as exc:
            self._append_backup_log(f"ОШИБКА: {exc}")
            messagebox.showerror("Ошибка экспорта", str(exc))


if __name__ == "__main__":
    app = PoolApp()
    app.mainloop()