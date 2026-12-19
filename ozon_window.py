from dataclasses import replace
from decimal import Decimal
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk
from urllib.parse import unquote, urlsplit
import webbrowser

from deals import Catalog, Offer, price_from_text, rubles, sort_offers
from ozon import (
    OZON_BROWSER_DIR, OZON_MULTIPACKS, SNAPSHOT_DATE, load_browser_offers, parse_browser_import,
    product_key, product_link, read_ozon_catalog, save_browser_offers, snapshot_offers,
)


UNIT_ORDER = "По цене за 1 шт."
TOTAL_ORDER = "По цене за нужное количество"
REGULAR_PRICE = "Витрина / другой банк"
BANK_PRICE = "С банками из акции"


class OzonWindow(tk.Toplevel):
    def __init__(self, parent: tk.Misc):
        super().__init__(parent)
        self.title("Энергетики на Ozon")
        self.geometry("1190x680")
        self.minsize(870, 530)

        self.quantity = tk.StringVar(self, value="1")
        self.order = tk.StringVar(self, value=UNIT_ORDER)
        self.payment = tk.StringVar(self, value=REGULAR_PRICE)
        self.query = tk.StringVar(self)
        self.url = tk.StringVar(self)
        self.pack_size = tk.StringVar(self)
        self.pack_price = tk.StringVar(self)
        self.offers = snapshot_offers()
        self.live_offers: dict[str, Offer] = {}
        self.browser_offers = {product_key(offer.url): offer for offer in load_browser_offers()}
        self.catalog_origin = (
            f"Сохранённая подборка · {len(self.offers)} позиций · собрана {SNAPSHOT_DATE}. "
            "Доставка по адресу не проверена."
        )
        self.status = tk.StringVar(self, value=self.catalog_origin)
        self.selection = tk.StringVar(self)
        self.entry_status = tk.StringVar(self)
        self.manual_offers: dict[str, Offer] = {}
        self.visible_offers: dict[str, Offer] = {}
        self.events: Queue[Catalog | str] = Queue()

        self.make_layout()
        self.show_status()
        for value in (self.quantity, self.order, self.payment, self.query):
            value.trace_add("write", self.render)
        self.protocol("WM_DELETE_WINDOW", self.withdraw)
        self.render()

    def make_layout(self):
        panel = ttk.Frame(self, padding=(24, 18, 24, 14))
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Энергетики на Ozon", style="Title.TLabel").pack(anchor="w")
        ttk.Label(panel, textvariable=self.status, style="Meta.TLabel", wraplength=800).pack(
            anchor="w", pady=(4, 12)
        )

        filters = ttk.Frame(panel)
        filters.pack(fill="x", pady=(0, 10))
        filters.columnconfigure(3, weight=1)
        ttk.Label(filters, text="Нужно штук").grid(row=0, column=0, sticky="w")
        ttk.Label(filters, text="Сортировка").grid(row=0, column=1, sticky="w", padx=(12, 0))
        ttk.Label(filters, text="Цена при оплате").grid(row=0, column=2, sticky="w", padx=(12, 0))
        ttk.Label(filters, text="Название, вкус или артикул").grid(row=0, column=3, sticky="w", padx=(12, 0))
        ttk.Spinbox(filters, from_=1, to=9999, textvariable=self.quantity, width=8).grid(
            row=1, column=0, sticky="ew"
        )
        ttk.Combobox(filters, textvariable=self.order, values=(UNIT_ORDER, TOTAL_ORDER), state="readonly",
                     width=28).grid(row=1, column=1, sticky="ew", padx=(12, 0))
        ttk.Combobox(filters, textvariable=self.payment, values=(REGULAR_PRICE, BANK_PRICE), state="readonly",
                     width=22).grid(row=1, column=2, sticky="ew", padx=(12, 0))
        search = ttk.Entry(filters, textvariable=self.query)
        search.grid(row=1, column=3, sticky="ew", padx=12)
        search.bind("<Return>", lambda _event: self.refresh_catalog())
        self.refresh_button = ttk.Button(filters, text="Обновить Ozon", command=self.refresh_catalog)
        self.refresh_button.grid(row=1, column=4, sticky="e")

        table_frame = ttk.Frame(panel)
        table_frame.pack(fill="both", expand=True)
        columns = ("product", "units", "price", "unit_price", "received", "total")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        for column, heading, width in zip(
            columns, ("Товар", "В упаковке", "За упаковку", "За 1 шт.", "Купите", "Итого без доставки"),
            (370, 100, 100, 95, 86, 146)
        ):
            anchor = "w" if column == "product" else "e"
            self.table.heading(column, text=heading, anchor=anchor)
            self.table.column(column, width=width, anchor=anchor, stretch=column == "product")
        self.table.tag_configure("alternate", background="#f7f9fa")
        self.table.bind("<<TreeviewSelect>>", self.select_offer)
        self.table.bind("<Double-1>", self.open_offer)
        self.table.bind("<Return>", self.open_offer)
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=(8, 6))
        self.open_button = ttk.Button(actions, text="Открыть товар", command=self.open_offer, state="disabled")
        self.open_button.pack(side="left")
        self.copy_button = ttk.Button(actions, text="Копировать ссылку", command=self.copy_offer, state="disabled")
        self.copy_button.pack(side="left", padx=6)
        ttk.Button(actions, text="Импорт из браузера", command=self.import_browser).pack(side="left", padx=6)
        ttk.Button(actions, text="Как собрать ещё", command=self.show_browser_help).pack(side="right", padx=(6, 0))
        ttk.Button(actions, text="Открыть витрину Ozon", command=lambda: webbrowser.open(OZON_MULTIPACKS)).pack(
            side="right"
        )
        ttk.Label(panel, textvariable=self.selection, style="Meta.TLabel", wraplength=820).pack(anchor="w")

        manual = ttk.LabelFrame(panel, text="Добавить предложение по ссылке", padding=(10, 4, 10, 7))
        manual.pack(fill="x", pady=(10, 0))
        manual.columnconfigure(0, weight=1)
        ttk.Label(manual, text="Ссылка на товар Ozon").grid(row=0, column=0, sticky="w")
        ttk.Label(manual, text="Штук в упаковке").grid(row=0, column=1, sticky="w", padx=(8, 0))
        ttk.Label(manual, text="Цена упаковки, ₽").grid(row=0, column=2, sticky="w", padx=(8, 0))
        ttk.Entry(manual, textvariable=self.url).grid(row=1, column=0, sticky="ew")
        ttk.Entry(manual, textvariable=self.pack_size, width=14).grid(row=1, column=1, sticky="ew", padx=(8, 0))
        ttk.Entry(manual, textvariable=self.pack_price, width=14).grid(row=1, column=2, sticky="ew", padx=8)
        ttk.Button(manual, text="Добавить", command=self.add_offer).grid(row=1, column=3)
        ttk.Label(manual, textvariable=self.entry_status, style="Meta.TLabel", wraplength=810).grid(
            row=2, column=0, columnspan=4, sticky="w"
        )

    def render(self, *_):
        self.table.delete(*self.table.get_children())
        self.visible_offers.clear()
        self.select_offer()
        try:
            wanted = int(self.quantity.get())
        except ValueError:
            wanted = 0
        if not 1 <= wanted <= 9999:
            self.selection.set("Введите количество от 1 до 9999 штук.")
            return

        query = self.query.get().casefold().replace("ягуар", "jaguar").split()
        unique = {product_key(offer.url): offer for offer in self.offers}
        unique.update(self.live_offers)
        unique.update(self.browser_offers)
        unique.update(self.manual_offers)
        filtered = [
            offer for key, offer in unique.items()
            if all(token in f"{offer.name.casefold().replace('ягуар', 'jaguar')} {key}" for token in query)
        ]
        bank_only = self.payment.get() == BANK_PRICE
        if bank_only:
            filtered = [
                replace(offer, price=offer.bank_price, old_price=None)
                for offer in filtered if offer.bank_price is not None
            ]
        ranked = sort_offers(filtered, wanted, by_discount=False, by_total=self.order.get() == TOTAL_ORDER)
        for index, offer in enumerate(ranked):
            received = offer.packs_for(wanted) * offer.pack_size
            item = self.table.insert("", "end", values=(
                offer.name, offer.pack_size, rubles(offer.price), rubles(offer.unit_price), received,
                rubles(offer.total_for(wanted)),
            ), tags=("alternate",) if index % 2 else ())
            self.visible_offers[item] = unique[product_key(offer.url)]
        if not ranked:
            self.selection.set("Для этих товаров цена с банками не указана." if bank_only else
                               "По этим условиям предложений нет.")

    def add_offer(self):
        link = product_link(self.url.get())
        if link is None:
            self.entry_status.set("Вставьте ссылку на карточку товара ozon.ru или короткую ссылку Ozon.")
            return
        try:
            size = int(self.pack_size.get())
        except ValueError:
            size = 0
        if not 1 <= size <= 9999:
            self.entry_status.set("Введите количество штук в одной упаковке.")
            return
        price = price_from_text(self.pack_price.get().strip().removesuffix("₽"))
        if (
            price is None
            or not Decimal("0.01") <= price <= Decimal("10000000")
            or price != price.quantize(Decimal("0.01"))
        ):
            self.entry_status.set("Введите полную цену одной упаковки.")
            return

        link_id = product_key(link)
        existing = self.browser_offers.get(link_id) or self.live_offers.get(link_id) or next(
            (offer for offer in self.offers if product_key(offer.url) == link_id), None
        )
        tail = unquote(urlsplit(link).path.strip("/").split("/")[-1])
        description = tail.removesuffix(f"-{link_id}").replace("-", " ")
        name = existing.name if existing else f"Товар Ozon · {description}"
        self.manual_offers[link_id] = Offer(
            "Ozon", name, price, None, link, pack_size=size, condition="Цена и количество введены вручную."
        )
        self.render()
        self.entry_status.set(f"Добавлено · {rubles(price / size)} за 1 шт.")

    def refresh_catalog(self):
        if self.refresh_button.instate(["disabled"]):
            return
        self.refresh_button.state(["disabled"])
        self.status.set("Проверяем витрину Ozon…")
        Thread(target=self.load_catalog, args=(self.query.get().strip(),), daemon=True).start()
        self.after(120, self.check_catalog)

    def load_catalog(self, query: str):
        try:
            self.events.put(read_ozon_catalog(query, self.events.put))
        except Exception:
            self.events.put(Catalog("Ozon", [], "не удалось загрузить витрину"))

    def check_catalog(self):
        try:
            event = self.events.get_nowait()
        except Empty:
            self.after(120, self.check_catalog)
            return
        if isinstance(event, str):
            self.status.set(event)
            self.after(120, self.check_catalog)
            return
        self.refresh_button.state(["!disabled"])
        if event.offers:
            self.live_offers.update((product_key(offer.url), offer) for offer in event.offers)
            self.show_status(f"Ozon загрузил {len(event.offers)} предложений. {event.delivery_note}")
            self.render()
        else:
            self.show_status(f"Ozon — {event.status}.")

    def show_status(self, message: str = ""):
        imported = f" Импортировано из браузера · {len(self.browser_offers)}." if self.browser_offers else ""
        self.status.set(" ".join(part for part in (message, self.catalog_origin + imported) if part))

    def import_browser(self):
        try:
            offers = parse_browser_import(self.clipboard_get())
        except tk.TclError:
            self.show_browser_help()
            return
        except ValueError as error:
            self.entry_status.set(str(error))
            self.show_browser_help()
            return
        if not offers:
            self.entry_status.set("В подборке нет товаров с ценой и указанным количеством.")
            return
        self.browser_offers.update((product_key(offer.url), offer) for offer in offers)
        message = f"Прочитано с Ozon · {len(offers)} позиций."
        try:
            save_browser_offers(list(self.browser_offers.values()))
        except OSError:
            message += " Подборка доступна в этом сеансе, файл не удалось сохранить."
        self.show_status(message)
        self.render()

    def show_browser_help(self):
        help_window = tk.Toplevel(self)
        help_window.title("Сбор предложений с открытых вкладок Ozon")
        help_window.transient(self)
        panel = ttk.Frame(help_window, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text=(
            "1. Откройте chrome://extensions (или edge://extensions) и включите режим разработчика.\n"
            "2. Нажмите «Загрузить распакованное расширение» и выберите папку ниже.\n"
            "3. На открытой странице Ozon нажмите в расширении «Собрать эту вкладку».\n"
            "4. Скопируйте подборку и нажмите «Импорт из браузера» в этом окне."
        ), justify="left").pack(anchor="w")
        path = tk.StringVar(help_window, value=str(OZON_BROWSER_DIR))
        ttk.Entry(panel, textvariable=path, width=86, state="readonly").pack(fill="x", pady=(10, 0))

    def selected_offer(self) -> Offer | None:
        selected = self.table.selection()
        return self.visible_offers.get(selected[0]) if selected else None

    def select_offer(self, _event=None):
        offer = self.selected_offer()
        details = ""
        if offer:
            details = f"{offer.name} · {offer.condition}"
            if offer.bank_price is not None:
                details += f" С банками {rubles(offer.bank_price)} · {rubles(offer.bank_price / offer.pack_size)}/шт."
            if offer.other_price is not None:
                details += f" Другой банк {rubles(offer.other_price)} · {rubles(offer.other_price / offer.pack_size)}/шт."
        self.selection.set(details)
        state = ["!disabled"] if offer else ["disabled"]
        self.open_button.state(state)
        self.copy_button.state(state)

    def open_offer(self, event=None):
        if event and event.type == tk.EventType.ButtonPress and not self.table.identify_row(event.y):
            return
        offer = self.selected_offer()
        if offer:
            webbrowser.open(offer.url)

    def copy_offer(self):
        offer = self.selected_offer()
        if offer:
            self.clipboard_clear()
            self.clipboard_append(offer.url)
            self.selection.set(f"Ссылка скопирована · {offer.name}")

