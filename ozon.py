from decimal import Decimal
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import Error, Page, TimeoutError

from deals import Catalog, Offer, price_from_text
from sources import CatalogError, read_catalog


OZON_CATEGORY = "https://www.ozon.ru/category/energeticheskie-napitki-9473/"
OZON_MULTIPACKS = "https://www.ozon.ru/category/energeticheskie-napitki-optom/"
OZON_SELLER = "https://www.ozon.ru/seller/ozon/energeticheskie-napitki-9473/"
OZON_JAGUAR = "https://www.ozon.ru/category/produkty-pitaniya-9200/jaguar-192858568/"
OZON_BROWSER_DIR = Path(__file__).with_name("ozon_browser")
OZON_IMPORT_FORMAT = "energy-deals-ozon"
OZON_IMPORT_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "EnergyDeals" / "ozon-import.json"
SNAPSHOT_DATE = "25.11.2026"
PRODUCT_PATH = re.compile(r"/product/(?:(?:[^/]+-)?([0-9]+))/?")
SHORT_PATH = re.compile(r"/t/[A-Za-z0-9_-]+/?")

SNAPSHOT = (
    ("Vulkan Ягодная Магма, 450 мл", 24, "1518", "3389541555", "energetik-vulkan-yagodnaya-magma-24-sht-x-450-ml"),
    ("Gorilla Mojito, 450 мл", 12, "861", "6033340334", "energeticheskiy-napitok-gorilla-mojito-mohito-450-ml-12-sht"),
    ("X-TURBO Asian Blast Персик-сакура, 450 мл", 1, "77", "2168029754",
     "energeticheskiy-napitok-x-turbo-asian-blast-persik-sakura-0-45-l"),
    ("Tornado Max Storm, 450 мл", 12, "965", "1766875854",
     "energeticheskiy-napitok-tornado-max-storm-12-sht-h-450-ml"),
    ("Adrenaline Rush, 449 мл", 12, "1567", "290031899",
     "energeticheskiy-napitok-adrenaline-rush-12-sht-h-449-ml"),
    ("Adrenaline Rush, 250 мл", 12, "1077", "161779933",
     "energeticheskiy-napitok-adrenaline-rush-12-sht-h-250-ml"),
    ("Tornado Max Black, 450 мл", 12, "1106", "1766875700",
     "energeticheskiy-napitok-tornado-max-black-12-sht-h-450-ml"),
    ("Adrenaline Rush Zero, 449 мл", 12, "1322", "1603834636",
     "napitok-energeticheskiy-adrenaline-rush-zero-0-449l-x12"),
    ("Burn Оригинальный, 449 мл", 12, "1567", "173559054",
     "energeticheskiy-napitok-burn-originalnyy-12-sht-h-449-ml"),
    ("Black Rocket Манго-Абрикос, 450 мл", 6, "632", "5873821628",
     "energeticheskiy-napitok-black-rocket-mango-abrikos-6-sht-h-450-ml"),
    ("Bull’s Head Ягодный микс, 450 мл", 1, "120", "5341696327",
     "energeticheskiy-napitok-bull-s-head-yagodnyy-miks-banka-0-45-l-1-sht"),
    ("Vulkan Цитрусовый взрыв, 450 мл", 24, "1518", "3389542495",
     "energetik-vulkan-tsitrusovyy-vzryv-24-sht-x-450-ml"),
    ("Vulkan Тропическая лава, 450 мл", 24, "1518", "3389541547",
     "energetik-vulkan-tropicheskaya-lava-24-sht-x-450-ml"),
    ("Gorilla Original, 450 мл", 12, "1224", "4293071937",
     "energeticheskiy-napitok-gorilla-original-12-sht-h-450-ml"),
    ("Gorilla Zero Sugar, 450 мл", 24, "2645", "929447123",
     "energeticheskiy-napitok-gorilla-zero-sugar-bez-sahara-24-sht-h-450-ml"),
    ("Gorilla Манго-кокос, 450 мл", 12, "1224", "4293071547",
     "energeticheskiy-napitok-gorilla-mango-kokos-12-sht-h-450-ml"),
    ("Gorilla Berry Bloom, 450 мл", 12, "1224", "4293071857",
     "energeticheskiy-napitok-gorilla-berry-bloom-chernika-chernaya-smorodina-12-sht-h-450-ml"),
    ("Gorilla Tropical Punch, 450 мл", 12, "1224", "4293071682",
     "energeticheskiy-napitok-gorilla-tropical-punch-tropicheskie-frukty-12-sht-h-450-ml"),
    ("Gorilla Original, 450 мл", 1, "107", "893941622",
     "energeticheskiy-napitok-gorilla-original-450-ml"),
    ("Flash Up Zero Mode Персик-Голубика, 450 мл", 1, "87", "3219352746",
     "energeticheskiy-napitok-flash-up-zero-mode-persik-golubika-450-ml"),
    ("Adrenaline Rush Silver Energy, 449 мл", 1, "117", "631546631",
     "energeticheskiy-napitok-adrenalin-rash-silver-energy-bez-sahara-0-449-l"),
    ("WK UP Йошта-Грейпфрут без сахара, 450 мл", 1, "119", "4203898479",
     "energeticheskiy-napitok-wk-up-bez-sahara-yoshta-greypfrut-450-ml-ozon-fresh"),
    ("Burn Персик-Манго, 449 мл", 1, "126", "342920025",
     "energeticheskiy-napitok-burn-persik-mango-0-449-l"),
    ("Adrenaline Rush Silver Energy Zero Sugar, 250 мл", 12, "1077", "755580774",
     "toniziruyushchiy-napitok-adrenalin-rash-silver-energy-zero-sugar-0-25-l-bez-sahara-banka-h12"),
    ("Drive Me Zero Sugar Гуава-Манго, 449 мл", 12, "940", "2157806585",
     "napitok-toniziruyushchiy-drive-me-zero-sugar-guava-mango-0-449l-h12"),
    ("WK UP Клубника-Киви без сахара", 12, "1482", "5323557017",
     "energetik-wk-up-bez-sahara-nizkokaloriynyy-12-sht-klubnika-kivi"),
    ("Power Torr Black Классический, 1 л", 6, "603", "215237046",
     "napitok-power-torr-black-klassicheskiy-gazirovannyy-1-l-h-6-sht"),
    ("Flash Up Zero Mode Персик-Голубика, 450 мл", 24, "2416", "2894487964",
     "energetik-bez-sahara-flash-up-zero-mode-persik-golubika-24-sht-h-0-45-l-toniziruyushchiy-napitok"),
    ("Tornado Max Russian, 450 мл", 12, "1106", "3527237682",
     "energeticheskiy-napitok-tornado-max-russian-450-ml-h-12-sht"),
    ("Volt Energy Без сахара, 450 мл", 24, "2449", "3574165173",
     "energeticheskiy-napitok-volt-energy-bez-sahara-0-45l-24sht"),
)


def product_link(value: str) -> str | None:
    try:
        url = urlsplit(value.strip())
    except ValueError:
        return None
    if url.scheme != "https" or url.netloc.lower() not in {"www.ozon.ru", "ozon.ru"}:
        return None
    if PRODUCT_PATH.fullmatch(url.path):
        return f"https://www.ozon.ru{url.path.rstrip('/')}/"
    if SHORT_PATH.fullmatch(url.path):
        return f"https://ozon.ru{url.path.rstrip('/')}"
    return None


def product_key(url: str) -> str:
    match = PRODUCT_PATH.fullmatch(urlsplit(url).path)
    return match[1] if match else url


def snapshot_offers() -> list[Offer]:
    offers = [
        Offer("Ozon", name, Decimal(price), None,
              f"https://www.ozon.ru/product/{slug}-{sku}/", pack_size=quantity,
              condition="Сохранённая цена открытой витрины. Актуальность и доставка по адресу не проверены.")
        for name, quantity, price, sku, slug in SNAPSHOT
    ]
    extra = Path(__file__).with_name("ozon_catalog.json")
    if extra.is_file():
        extra_offers = parse_ozon_rows(
            json.loads(extra.read_text(encoding="utf-8"))["offers"],
            "Сохранённая цена открытой витрины. Актуальность и доставка по адресу не проверены.",
        )
        seen = {product_key(offer.url) for offer in offers}
        offers.extend(offer for offer in extra_offers if product_key(offer.url) not in seen)
    return offers


def pack_size_from_name(name: str) -> int | None:
    name = name.lower().replace("ё", "е")
    if re.search(r"\d+\s*(?:шт\.?|бан(?:ка|ки|ок)|бутыл(?:ка|ки|ок))\s*(?:в подарок|бесплатно)", name):
        return None

    volume = r"\d+(?:[.,]\d+)?\s*(?:мл|ml|л|l)(?=[xх]|[^\w]|$)"
    units = r"шт(?:ук[аи]?)?\.?|бан(?:ка|ки|ок)?\.?|бутыл(?:ка|ки|ок)"
    patterns = (
        rf"(?<![\d.,])([1-9]\d{{0,2}})\s*(?:{units})(?!\w)",
        rf"\b{volume}\s*[xх×*]\s*([1-9]\d{{0,2}})(?![\d.,])",
        rf"(?<![\d.,])([1-9]\d{{0,2}})\s*[xх×*]\s*{volume}",
        r"\b(?:набор|комплект)\s+из\s+([1-9]\d{0,2})(?!\d)",
    )
    counts = {int(value) for pattern in patterns for value in re.findall(pattern, name)}
    if len(counts) == 1:
        return counts.pop()
    if counts or re.search(r"\b(?:оптом|набор|комплект|ящик|упаковк)", name):
        return None
    return 1 if re.search(volume, name) else None


def read_money(value: object) -> Decimal | None:
    if not isinstance(value, str) or not re.fullmatch(r"\s*\d[\d\s]*(?:[.,]\d{1,2})?\s*₽?\s*", value):
        return None
    amount = price_from_text(value.replace("₽", ""))
    return amount if amount is not None and amount <= Decimal("10000000") else None


def parse_ozon_rows(rows: list, source_note: str) -> list[Offer]:
    offers = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str) or not isinstance(row.get("name"), str):
            continue
        link = product_link(row["url"])
        name = " ".join(row["name"].split())[:400]
        bank = read_money(row.get("bankPrice"))
        other = read_money(row.get("otherPrice"))
        listed = read_money(row.get("listedPrice"))
        price = other or listed
        old = read_money(row.get("oldPrice"))
        unit = read_money(row.get("unitPrice"))
        if not link or not name or price is None:
            continue
        size = row.get("packSize")
        if type(size) is not int or not 1 <= size <= 999:
            size = pack_size_from_name(name)
            if unit is not None and (size is None or size == 1 and unit != price):
                unit_base = listed or bank or price
                approximate = int(unit_base / unit)
                candidates = {
                    count for count in range(max(1, approximate - 30), min(999, approximate + 30) + 1)
                    if abs(unit_base / count - unit) <= Decimal("1")
                }
                if size not in candidates:
                    size = next(iter(candidates)) if len(candidates) == 1 else None
        if size is None:
            continue
        item_note = row.get("note") if isinstance(row.get("note"), str) else ""
        offers[product_key(link)] = Offer(
            "Ozon", name, price, old if old and old > price else None, link, pack_size=size,
            condition=item_note or source_note, bank_price=bank, other_price=other
        )
    return list(offers.values())


def parse_browser_import(value: str) -> list[Offer]:
    if len(value) > 4_000_000:
        raise ValueError("Подборка слишком большая. Импортируйте её частями.")
    try:
        payload = json.loads(value)
    except (ValueError, RecursionError):
        raise ValueError("В буфере нет подборки из расширения Ozon.") from None
    if not isinstance(payload, dict) or payload.get("format") != OZON_IMPORT_FORMAT:
        raise ValueError("В буфере нет подборки из расширения Ozon.")
    rows = payload.get("offers")
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("Не удалось прочитать подборку из браузера.")
    safe_rows = [{key: val for key, val in row.items() if key != "note"} for row in rows if isinstance(row, dict)]
    return parse_ozon_rows(safe_rows, "Импорт из открытой вкладки Ozon. Доставка в приложении не проверена.")


def load_browser_offers() -> list[Offer]:
    if not OZON_IMPORT_FILE.is_file():
        return []
    try:
        return parse_browser_import(OZON_IMPORT_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []


def save_browser_offers(offers: list[Offer]):
    def amount(value: Decimal | None) -> str:
        return format(value, "f") if value is not None else ""

    rows = [
        {"name": offer.name, "url": offer.url, "packSize": offer.pack_size, "listedPrice": amount(offer.price),
         "bankPrice": amount(offer.bank_price), "otherPrice": amount(offer.other_price),
         "oldPrice": amount(offer.old_price)}
        for offer in offers
    ]
    directory = OZON_IMPORT_FILE.parent
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump({"format": OZON_IMPORT_FORMAT, "offers": rows}, stream, ensure_ascii=False)
        except (ValueError, OSError):
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(OZON_IMPORT_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def collect_ozon_cards(page: Page, collector: str) -> list[Offer]:
    products = page.locator('a[href*="/product/"]:visible')
    try:
        products.first.wait_for(timeout=7000)
    except TimeoutError:
        if page.get_by_text("Подтвердите возраст", exact=True).filter(visible=True).count():
            raise CatalogError("Ozon просит подтвердить возраст на своём сайте") from None
        return []

    offers = {}
    for _ in range(18):
        rows = page.evaluate(f"() => {{ {collector}\n return globalThis.energyDealsCollectOzon(); }}")
        for offer in parse_ozon_rows(rows, "Цена открытой витрины Ozon. Доставка по адресу не проверена."):
            offers[product_key(offer.url)] = offer
        shifted = page.evaluate(
            "() => { const before = scrollY; window.scrollBy(0, Math.max(500, innerHeight * .85)); "
            "return scrollY !== before; }"
        )
        page.wait_for_timeout(250 if shifted else 500)
        if not shifted:
            rows = page.evaluate("() => globalThis.energyDealsCollectOzon()")
            for offer in parse_ozon_rows(rows, "Цена открытой витрины Ozon. Доставка по адресу не проверена."):
                offers[product_key(offer.url)] = offer
            break
    return list(offers.values())


def next_catalog_url(page: Page) -> str | None:
    current = urlsplit(page.url)
    current_number = parse_qs(current.query).get("page", ["1"])[0]
    if not current_number.isdecimal():
        return None
    page_number = str(int(current_number) + 1)
    next_link = page.locator('a[rel="next"][href], a[href*="page="]').evaluate_all(
        """(links, number) => {
            const locationURL = new URL(location.href);
            const next = links.find(link => {
                const url = new URL(link.href);
                return url.origin === locationURL.origin && url.pathname === locationURL.pathname &&
                    url.searchParams.get("text") === locationURL.searchParams.get("text") &&
                    (link.rel === "next" || url.searchParams.get("page") === number);
            });
            return next?.href ?? null;
        }""", page_number
    )
    return next_link


def catalog_urls(query: str) -> tuple[str, ...]:
    def search(text: str) -> str:
        return "https://www.ozon.ru/search/?" + urlencode({"text": text})

    if query:
        return search(f"энергетик {query}"), search(f"энергетик {query} упаковка")
    return (
        OZON_CATEGORY, OZON_MULTIPACKS, OZON_JAGUAR, OZON_SELLER,
        *(search(text) for text in (
            "энергетик 6 шт", "энергетик 12 шт", "энергетик 24 шт",
            "энергетик без сахара", "энергетик поштучно",
        )),
    )


def read_ozon_catalog(query: str = "", report=None) -> Catalog:
    urls = catalog_urls(query)
    collector = (OZON_BROWSER_DIR / "collector.js").read_text(encoding="utf-8")

    def read(page: Page, _address: str) -> tuple[list[Offer], str]:
        offers = {}
        visited = set()
        note = "Цены открытой витрины. Доставка по адресу не проверена."
        for scope in urls:
            next_url = scope
            for _ in range(8):
                if next_url is None or next_url in visited:
                    break
                visited.add(next_url)
                if next_url != urls[0]:
                    try:
                        response = page.goto(next_url, wait_until="domcontentloaded", timeout=15000)
                    except Error:
                        break
                    if response is None or response.status >= 400:
                        if response and response.status in (401, 403, 429):
                            if not offers:
                                raise CatalogError("сайт ограничил доступ")
                            return list(offers.values()), note + " Ozon ограничил доступ к следующим страницам."
                        break
                try:
                    found = collect_ozon_cards(page, collector)
                except CatalogError as error:
                    if not offers:
                        raise
                    return list(offers.values()), note + f" {error}."
                for offer in found:
                    offers[product_key(offer.url)] = offer
                if report is not None:
                    report(f"Проверено страниц · {len(visited)}. Найдено предложений · {len(offers)}.")
                next_url = next_catalog_url(page)
        if not offers:
            raise CatalogError("не удалось прочитать цены и количество на карточках")
        return list(offers.values()), note

    return read_catalog("Ozon", urls[0], read, "")
