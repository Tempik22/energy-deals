from datetime import datetime
from queue import Empty, Queue
import sys
from threading import Thread
import tkinter as tk
from tkinter import ttk
import webbrowser

from deals import Catalog, Offer, rubles, sort_offers
from ozon_window import OzonWindow
from sources import SOURCES, find_catalogs, read_magnit_interactively


class EnergyDeals:
    def __init__(self, window: tk.Tk):
        self.window = window
        window.title("Скидки на энергетики")
        window.geometry("1040x650")
        window.minsize(850, 480)

        self.address = tk.StringVar()
        self.quantity = tk.StringVar(value="1")
        self.order = tk.StringVar(value="Сначала самые дешёвые")
        self.only_discounts = tk.BooleanVar()
        self.summary = tk.StringVar(value="Укажите адрес, чтобы загрузить предложения.")
        self.sources_status = tk.StringVar(value=" · ".join(source for source, _url, _read in SOURCES))
        self.selection = tk.StringVar()
        self.catalogs: list[Catalog] = []
        self.visible_offers: dict[str, Offer] = {}
        self.events: Queue = Queue()
        self.busy = False
        self.signing_in = False
        self.checked_address = ""
        self.checked_at = ""
        self.ozon_window: OzonWindow | None = None

        self.make_layout()
        self.quantity.trace_add("write", self.refresh_quantity)
        self.window.after(100, self.read_events)

    def make_layout(self):
        style = ttk.Style(self.window)
        style.theme_use("clam")
        background = "#f3f5f8"
        ink = "#152b38"
        accent = "#16765a"
        self.window.configure(background=background)
        style.configure(".", font=("Segoe UI", 10), background=background, foreground=ink)
        style.configure("Title.TLabel", font=("Segoe UI", 23, "bold"))
        style.configure("Meta.TLabel", foreground="#4b606a")
        style.configure("Search.TButton", padding=(14, 8), background=accent, foreground="white",
                        font=("Segoe UI", 10, "bold"), borderwidth=0)
        style.map("Search.TButton", background=[("disabled", "#879a94"), ("active", "#125e49")])
        style.configure("Treeview", rowheight=34, background="white", fieldbackground="white", borderwidth=0)
        style.configure("Treeview.Heading", padding=(8, 9), font=("Segoe UI", 10, "bold"))
        style.map("Treeview", background=[("selected", "#d4ecdf")], foreground=[("selected", ink)])

        panel = ttk.Frame(self.window, padding=(24, 18, 24, 16))
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Скидки на энергетики", style="Title.TLabel").pack(anchor="w")
        ttk.Label(panel, text="Цены и акции в доставках по вашему адресу", style="Meta.TLabel").pack(
            anchor="w", pady=(2, 17)
        )

        search = ttk.Frame(panel)
        search.pack(fill="x")
        search.columnconfigure(0, weight=1)
        ttk.Label(search, text="Адрес доставки (город, улица и дом)").grid(row=0, column=0, sticky="w")
        ttk.Label(search, text="Количество").grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.address_entry = ttk.Entry(search, textvariable=self.address)
        self.address_entry.grid(row=1, column=0, sticky="ew", ipady=5)
        self.address_entry.bind("<Return>", self.start_search)
        self.address_entry.focus_set()
        ttk.Spinbox(search, from_=1, to=99, textvariable=self.quantity, width=10).grid(
            row=1, column=1, sticky="w", padx=12, ipady=5
        )
        self.search_button = ttk.Button(search, text="Найти предложения", command=self.start_search,
                                        style="Search.TButton")
        self.search_button.grid(row=1, column=2, sticky="e")

        filters = ttk.Frame(panel)
        filters.pack(fill="x", pady=(14, 10))
        sort = ttk.Combobox(filters, textvariable=self.order, width=28, state="readonly",
                            values=("Сначала самые дешёвые", "Сначала самые большие скидки"))
        sort.pack(side="left")
        sort.bind("<<ComboboxSelected>>", lambda _event: self.show_offers())
        ttk.Checkbutton(filters, text="Только со скидкой", variable=self.only_discounts,
                        command=self.show_offers).pack(side="left", padx=12)
        self.open_button = ttk.Button(filters, text="Открыть товар", command=self.open_offer, state="disabled")
        self.open_button.pack(side="right")
        ttk.Button(filters, text="Ozon", command=self.show_ozon).pack(side="right", padx=(0, 8))
        self.magnit_button = ttk.Button(filters, text="Войти в «Магнит»", command=self.start_magnit)

        table_area = ttk.Frame(panel)
        table_area.pack(fill="both", expand=True)
        fields = ("source", "name", "price", "discount", "subtotal")
        self.table = ttk.Treeview(table_area, columns=fields, show="headings", selectmode="browse")
        for field, label, width, anchor in zip(
            fields, ("Доставка", "Энергетик", "Цена за шт.", "Скидка", "Товары, всего"),
            (105, 435, 107, 105, 119), ("w", "w", "e", "e", "e")
        ):
            self.table.heading(field, text=label, anchor=anchor)
            self.table.column(field, width=width, anchor=anchor, stretch=field == "name")
        self.table.tag_configure("alternate", background="#f7f9fa")
        self.table.bind("<<TreeviewSelect>>", self.select_offer)
        self.table.bind("<Double-1>", self.open_offer)
        self.table.bind("<Return>", self.open_offer)
        scroll = ttk.Scrollbar(table_area, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        ttk.Label(panel, textvariable=self.selection, style="Meta.TLabel", wraplength=770).pack(
            anchor="w", pady=(9, 2)
        )
        ttk.Label(panel, textvariable=self.summary).pack(anchor="w")
        ttk.Label(panel, textvariable=self.sources_status, style="Meta.TLabel", wraplength=770).pack(
            anchor="w", pady=(3, 0)
        )

    def get_quantity(self) -> int | None:
        try:
            quantity = int(self.quantity.get())
        except ValueError:
            return None
        return quantity if 1 <= quantity <= 99 else None

    def show_ozon(self):
        if self.ozon_window is None or not self.ozon_window.winfo_exists():
            self.ozon_window = OzonWindow(self.window)
            quantity = self.get_quantity()
            if quantity is not None:
                self.ozon_window.quantity.set(str(quantity))
        self.ozon_window.deiconify()
        self.ozon_window.lift()
        self.ozon_window.focus_set()

    def start_search(self, _event=None):
        if self.busy:
            return
        address = self.address.get().strip()
        if len(address) < 8 or not any(character.isdigit() for character in address):
            self.summary.set("Введите город, улицу и номер дома.")
            self.address_entry.focus_set()
            return
        if self.get_quantity() is None:
            self.summary.set("Введите количество от 1 до 99.")
            return

        self.busy = True
        self.checked_address = address
        self.checked_at = ""
        self.catalogs.clear()
        self.sources_status.set("")
        self.search_button.state(["disabled"])
        self.address_entry.state(["disabled"])
        self.show_offers()
        self.summary.set("Загружаем каталоги по адресу…")
        Thread(target=self.load, args=(address,), daemon=True).start()

    def load(self, address: str):
        try:
            find_catalogs(address, self.events.put)
        except Exception:
            self.events.put("Не удалось завершить поиск. Запустите его ещё раз.")
        finally:
            self.events.put(None)

    def start_magnit(self):
        if self.busy or not self.checked_address:
            return
        if self.address.get().strip() != self.checked_address:
            self.summary.set("Сначала выполните поиск по новому адресу.")
            return
        self.busy = True
        self.signing_in = True
        self.search_button.state(["disabled"])
        self.address_entry.state(["disabled"])
        self.magnit_button.state(["disabled"])
        self.show_offers()
        Thread(target=self.load_magnit, args=(self.checked_address,), daemon=True).start()

    def load_magnit(self, address: str):
        try:
            self.events.put(read_magnit_interactively(address))
        except Exception:
            self.events.put(Catalog("Магнит", [], "не удалось завершить вход"))
        finally:
            self.events.put(None)

    def read_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if isinstance(event, Catalog):
                    self.catalogs = [catalog for catalog in self.catalogs if catalog.source != event.source]
                    self.catalogs.append(event)
                    self.show_offers()
                    self.sources_status.set(" · ".join(
                        f"{catalog.source} - {catalog.status}"
                        for catalog in sorted(self.catalogs, key=lambda item: item.source)
                    ))
                elif event is None:
                    self.busy = False
                    self.signing_in = False
                    self.checked_at = datetime.now().strftime("%H:%M")
                    self.search_button.state(["!disabled"])
                    self.address_entry.state(["!disabled"])
                    self.show_offers()
                    if any(catalog.source == "Магнит" and not catalog.offers for catalog in self.catalogs):
                        self.magnit_button.pack(side="right", padx=(0, 8))
                        self.magnit_button.state(["!disabled"])
                    else:
                        self.magnit_button.pack_forget()
                else:
                    self.sources_status.set(event)
        except Empty:
            pass
        self.window.after(100, self.read_events)

    def refresh_quantity(self, *_args):
        if self.get_quantity() is not None:
            self.show_offers()

    def show_offers(self):
        quantity = self.get_quantity()
        if quantity is None:
            return
        offers = [offer for catalog in self.catalogs for offer in catalog.offers]
        ordered = sort_offers(offers, quantity, self.order.get().startswith("Сначала самые большие"))
        if self.only_discounts.get():
            ordered = [offer for offer in ordered if offer.old_price is not None]

        self.table.delete(*self.table.get_children())
        self.visible_offers.clear()
        self.selection.set("")
        self.open_button.state(["disabled"])
        for index, offer in enumerate(ordered):
            discount = f"−{offer.discount:.0f}%" if offer.discount else "-"
            if offer.condition and offer.discount:
                discount += " по карте"
            item = self.table.insert("", "end", values=(
                offer.source, offer.name, rubles(offer.unit_price), discount, rubles(offer.total_for(quantity))
            ), tags=("alternate",) if index % 2 else ())
            self.visible_offers[item] = offer

        if self.signing_in:
            self.summary.set("В браузере войдите в «Магнит» и выберите тот же адрес доставки.")
        elif self.busy:
            self.summary.set(f"Загружаем каталоги по адресу… Показано предложений {len(ordered)}.")
        elif ordered:
            self.summary.set(
                f"{self.checked_address} · Предложений {len(ordered)} · "
                f"За {quantity} шт. без доставки · {self.checked_at}"
            )
        elif self.catalogs:
            self.summary.set("По выбранным условиям нет предложений.")
        else:
            self.summary.set("Укажите адрес, чтобы загрузить предложения.")

    def selected_offer(self) -> Offer | None:
        selected = self.table.selection()
        return self.visible_offers.get(selected[0]) if selected else None

    def select_offer(self, _event=None):
        offer = self.selected_offer()
        if offer is None:
            self.open_button.state(["disabled"])
            self.selection.set("")
            return
        catalog = next(catalog for catalog in self.catalogs if catalog.source == offer.source)
        details = [offer.name]
        if offer.old_price:
            details.append(f"До скидки {rubles(offer.old_price)}")
        details.append(f"В наличии {offer.stock} шт." if offer.stock is not None else
                       "Точное количество уточняйте в магазине")
        details.append(offer.condition)
        details.append(catalog.delivery_note)
        self.selection.set(" · ".join(part for part in details if part))
        self.open_button.state(["!disabled"] if offer.url else ["disabled"])

    def open_offer(self, event=None):
        if event and event.type == tk.EventType.ButtonPress and not self.table.identify_row(event.y):
            return
        offer = self.selected_offer()
        if offer and offer.url:
            webbrowser.open(offer.url)


if __name__ == "__main__":
    root = tk.Tk()
    app = EnergyDeals(root)
    if "--ozon" in sys.argv[1:]:
        root.after_idle(app.show_ozon)
    root.mainloop()
