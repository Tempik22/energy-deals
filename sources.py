from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import Error, Locator, Page, TimeoutError, sync_playwright

from deals import Catalog, Offer, price_from_text


class CatalogError(Exception):
    pass


def address_key(value: str) -> list[str]:
    value = value.lower().replace("ё", "е")
    value = re.sub(r"(?<=\d)[\s,]*(?:корпус|корп|к)\.?\s*(?=\d)", "к", value)
    value = re.sub(r"(?<=\d)[\s,]*(?:строение|стр|с)\.?\s*(?=\d)", "с", value)
    words = re.findall(r"[а-яa-z0-9]+", value)
    markers = {"россия", "г", "город", "ул", "улица", "д", "дом"}
    return [word for word in words if word not in markers]


def choose_address(page: Page, field: Locator, address: str, suggestions: Locator, reverse_lines: bool = False):
    type_address(field, address)
    expected = address_key(address)
    deadline = monotonic() + 11
    repeat_at = monotonic() + 4
    received_suggestions = False
    while monotonic() < deadline:
        labels = suggestions.all_inner_texts()
        received_suggestions = received_suggestions or bool(labels)
        for position, label in enumerate(labels):
            reversed_label = " ".join(reversed(label.strip().splitlines())) if reverse_lines else ""
            if address_key(label) == expected or (reversed_label and address_key(reversed_label) == expected):
                suggestions.nth(position).click()
                return
        if not received_suggestions and repeat_at and monotonic() >= repeat_at:
            field.clear()
            type_address(field, address)
            repeat_at = 0
        page.wait_for_timeout(200)
    if received_suggestions:
        raise CatalogError("уточните адрес в формате подсказок магазина")
    raise CatalogError("магазин не нашёл адрес")


def has_address(label: str, address: str) -> bool:
    expected = " ".join(address_key(address))
    shown = " " + " ".join(address_key(label)) + " "
    return f" {expected} " in shown


def assert_header_address(header: Locator, address: str, timeout: int = 8):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if any(has_address(label, address) for label in header.all_inner_texts()):
            return
        header.page.wait_for_timeout(250)
    raise CatalogError("сайт не подтвердил адрес доставки")


def parse_offers(source: str, rows: list[dict], host: str) -> list[Offer]:
    offers = {}
    for row in rows:
        price = price_from_text(row["price"])
        old_price = price_from_text(row.get("old_price", ""))
        url = row["url"]
        if not price or not row["name"] or (url and urlsplit(url).hostname != host):
            continue
        old_price = old_price if old_price and old_price > price else None
        name = " ".join(row["name"].split())
        offers[url or name] = Offer(
            source, name, price, old_price, url,
            row.get("stock"), row.get("condition", "")
        )
    return list(offers.values())


def launch_browser(playwright, headless: bool):
    for channel in ("chrome", "msedge"):
        try:
            return playwright.chromium.launch(channel=channel, headless=headless, timeout=10000)
        except Error:
            continue
    raise CatalogError("не удалось запустить Chrome или Microsoft Edge")


def read_catalog(source: str, url: str, read: Callable, address: str, interactive: bool = False) -> Catalog:
    try:
        with sync_playwright() as playwright:
            browser = launch_browser(playwright, headless=not interactive)
            try:
                page = browser.new_page(locale="ru-RU", viewport={"width": 1280, "height": 850})
                page.set_default_timeout(8000)
                response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
                if response is None or response.status >= 400:
                    raise CatalogError("сайт ограничил доступ" if response and response.status in (401, 403, 429)
                                       else "каталог временно недоступен")
                headline = page.locator("body").inner_text()[:700].lower()
                if not headline.strip() and not page.title().strip():
                    try:
                        page.wait_for_function("document.body.innerText.trim().length > 0", timeout=4500)
                    except TimeoutError:
                        raise CatalogError("сайт вернул пустую страницу") from None
                    headline = page.locator("body").inner_text()[:700].lower()
                if any(marker in " ".join(headline.split()) for marker in (
                    "отключите vpn", "доступ к сервису временно запрещён",
                    "проверьте настройки интернета и vpn", "forbidden",
                )):
                    raise CatalogError("сайт ограничил доступ")
                offers, delivery_note = read(page, address)
                status = f"{len(offers)} предложений" if offers else "по адресу нет предложений"
                return Catalog(source, offers, status, delivery_note)
            finally:
                browser.close()
    except CatalogError as error:
        return Catalog(source, [], str(error))
    except TimeoutError:
        return Catalog(source, [], "сайт не ответил или изменил каталог")
    except Error:
        message = "окно браузера закрыто или каталог не загрузился" if interactive else "не удалось прочитать каталог"
        return Catalog(source, [], message)


def find_catalogs(address: str, report: Callable[[Catalog], None]):
    with ThreadPoolExecutor(max_workers=2) as executor:
        tasks = [
            executor.submit(read_catalog, source, url, read, address)
            for source, url, read in SOURCES
        ]
        for task in as_completed(tasks):
            report(task.result())

def type_address(field: Locator, address: str):
    field.click()
    field.fill(address)
    field.press("End")
    field.press("Space")
    field.press("Backspace")


def load_more(cards: Locator, button: Locator) -> bool:
    for _ in range(7):
        if not button.is_visible():
            return True
        try:
            next_card = cards.nth(cards.count())
            button.click(timeout=4500)
            next_card.wait_for(state="attached", timeout=5500)
        except TimeoutError:
            return not button.is_visible()
    return not button.is_visible()


def dixy_catalog(page: Page, address: str) -> tuple[list[Offer], str]:
    page.get_by_text("Укажи способ получения заказа", exact=True).filter(visible=True).last.click()
    field = page.get_by_placeholder("Введи город, улицу и дом", exact=True).filter(visible=True).first
    page.get_by_text("Открыть Яндекс Карты", exact=True).filter(visible=True).first.wait_for()
    choose_address(page, field, address, page.locator(".map-dixy-address__list-item:visible"))

    deliverable = page.get_by_text("Доставка из магазина:", exact=True).filter(visible=True)
    unavailable = page.get_by_text("Доставка недоступна", exact=False).filter(visible=True)
    deliverable.or_(unavailable).first.wait_for()
    if unavailable.count():
        raise CatalogError("доставка по этому адресу недоступна")
    page.get_by_role("button", name="Выбрать", exact=True).filter(visible=True).first.click()
    field.wait_for(state="hidden")
    assert_header_address(page.locator("header"), address)

    page.goto("https://dixy.ru/catalog/voda-soki-napitki/energetik/", wait_until="domcontentloaded")
    assert_header_address(page.locator("header"), address)
    cards = page.locator('article.card:visible').filter(
        has=page.locator('img[alt*="энергет" i]')
    )
    cards.first.wait_for()
    complete = load_more(cards, page.get_by_role("button", name=re.compile(r"^Показать ещ[её]$", re.I)).first)
    rows = cards.evaluate_all(r"""cards => cards.flatMap(card => {
        const link = card.querySelector("a.card__link[href*='/product/']");
        const image = link?.querySelector('img[alt*="энергет" i]');
        const prices = card.querySelector('.card__price-num');
        if (!image || !prices || /только самовывоз|нет в наличии|нет в продаже|сообщить о поступлении/i.test(card.innerText)) {
            return [];
        }
        const amount = node => node?.textContent.replace(/руб\.?|₽/gi, '') ?? '';
        const tags = card.querySelector('.badges')?.innerText ?? '';
        const condition = /по карте/i.test(tags) ? 'Цена по карте «Дикси»' : '';
        return [{
            name: image.alt, url: link.href, price: amount(prices),
            old_price: amount(card.querySelector('.card__price-crossed')), condition
        }];
    })""")
    offers = parse_offers("Дикси", rows, "dixy.ru")
    if not offers and cards.filter(has_text=re.compile("только самовывоз", re.I)).count():
        raise CatalogError("витрина показывает энергетики только для самовывоза")
    return offers, delivery_note(complete)


METRO_CATEGORY = "https://online.metro-cc.ru/category/bezalkogolnye-napitki/energetiki"


def metro_catalog(page: Page, address: str) -> tuple[list[Offer], str]:
    header_address = page.locator(".header-common__address-button")
    header_address.click()
    page.get_by_text("Город, улица, дом", exact=True).filter(visible=True).first.click()
    field = page.locator(".multiselect__input:visible").last
    choose_address(page, field, address, page.locator(".multiselect-custom__item-el:visible"), reverse_lines=True)
    select = page.get_by_role("button", name="Выбрать", exact=True).filter(visible=True).first
    unavailable = page.get_by_text(re.compile(r"доставка недоступна|за пределами зоны доставки", re.I)).filter(visible=True)
    try:
        select.click()
    except TimeoutError:
        if unavailable.count():
            raise CatalogError("доставка по этому адресу недоступна") from None
        raise
    field.wait_for(state="hidden")
    assert_header_address(header_address, address)
    page.goto(METRO_CATEGORY, wait_until="commit")
    page.get_by_role("heading", name="Энергетические напитки", exact=True).first.wait_for()
    assert_header_address(header_address, address)
    if "доставка" not in header_address.inner_text().lower():
        raise CatalogError("магазин не переключился на доставку")

    close = page.locator(".confirm-age__close-btn:visible")
    if close.count():
        close.first.click()
    cards = page.locator('.product-card__content:has(a[data-qa="product-card-name"])')
    cards.first.wait_for()
    complete = load_more(cards, page.locator(".subcategory-or-type__load-more").first)

    rows = cards.evaluate_all(r"""cards => cards.flatMap(card => {
        const link = card.querySelector('a[data-qa="product-card-name"][data-gtm-in-stock="1"]');
        const current = card.querySelector('.product-unit-prices__actual');
        const unit = current?.querySelector('.product-price__unit')?.innerText ?? '';
        const amount = node => ['rubles', 'penny']
            .map(part => node?.querySelector('.product-price__sum-' + part)?.textContent ?? '').join('');
        if (!link || !current || /уп/.test(unit)) return [];
        return [{
            name: link.innerText, url: link.href, price: amount(current),
            old_price: amount(card.querySelector('.product-unit-prices__old'))
        }];
    })""")
    return parse_offers("METRO", rows, "online.metro-cc.ru"), delivery_note(complete)


def delivery_note(complete: bool) -> str:
    note = "Стоимость доставки уточняйте при оформлении"
    return note if complete else note + " · Часть каталога не загрузилась"

MAGNIT_CATEGORY = "https://magnit.ru/catalog/63823-testmmenergetiki"
PYATEROCHKA_CATEGORY = "https://5ka.ru/catalog/energetiki--251C13467/"
LAVKA_HOME = "https://lavka.yandex.ru/"
MAGNIT_SIGN_IN_REQUIRED = "для адреса доставки нужен вход в аккаунт"


def magnit_catalog(page: Page, address: str, interactive: bool = False) -> tuple[list[Offer], str]:
    header = page.locator('[data-test-id="map-button"]')
    header.click()
    page.locator(".pl-segment").filter(has_text=re.compile(r"^Доставка$")).locator("input").click()
    panel = page.locator(".pl-shop-select.delivery")
    panel.wait_for()
    sign_in = panel.get_by_role("button", name="Войдите в аккаунт", exact=True)
    if interactive:
        if sign_in.is_visible():
            sign_in.click()
        assert_header_address(header, address, timeout=180)
        page.goto(MAGNIT_CATEGORY, wait_until="domcontentloaded")
    elif sign_in.is_visible():
        raise CatalogError(MAGNIT_SIGN_IN_REQUIRED)
    else:
        fill_store_address(page, address, panel)

    assert_header_address(header, address)
    cards = page.locator('[data-test-id="v-product-preview"]:visible')
    cards.first.wait_for()
    complete = load_more(cards, page.get_by_role("button", name=re.compile(r"^Показать ещ[её]$", re.I)).first)
    rows = cards.evaluate_all(r"""cards => cards.flatMap(card => {
        const buy = card.querySelector('[data-test-id="v-product-preview-basket-button"]');
        if (!buy || buy.disabled || buy.getAttribute('aria-disabled') === 'true' ||
            /нет в наличии|только самовывоз|товар закончился/i.test(card.innerText)) return [];
        const amount = suffix => card.querySelector(
            '.unit-catalog-product-preview-prices__' + suffix
        )?.innerText.replace(/₽/g, '') ?? '';
        return [{
            name: card.querySelector('.unit-catalog-product-preview-title')?.innerText ?? '',
            url: card.querySelector('a[href]')?.href ?? '',
            price: amount('regular'),
            old_price: amount('sale'),
        }];
    })""")
    return parse_offers("Магнит", rows, "magnit.ru"), delivery_note(complete)


def read_magnit_interactively(address: str) -> Catalog:
    def read(page: Page, delivery_address: str):
        return magnit_catalog(page, delivery_address, interactive=True)

    return read_catalog("Магнит", MAGNIT_CATEGORY, read, address, interactive=True)


def fill_store_address(page: Page, address: str, panel: Locator):
    placeholder = re.compile(r"адрес|город|улиц", re.I)
    address_field = panel.get_by_role("textbox", name=placeholder).or_(panel.get_by_placeholder(placeholder))
    field = address_field.filter(visible=True).first
    points = panel.get_by_role("option").or_(panel.locator(
        '[data-testid*="suggest-item"], [data-test-id*="suggest-item"], [class*="suggestion-item"]'
    )).or_(panel.get_by_role("button").filter(has_text=re.compile(r"\d")))
    choose_address(page, field, address, points.filter(visible=True), reverse_lines=True)
    confirm = panel.get_by_role("button", name=re.compile(
        r"^(?:Выбрать|Подтвердить|Сохранить)(?: адрес)?$|^Доставить сюда$|^Готово$", re.I
    )).filter(visible=True).first
    if confirm.is_visible():
        confirm.click()
    unavailable = page.get_by_text(re.compile(r"доставка недоступна|не доставляем по этому адресу", re.I))
    if unavailable.filter(visible=True).first.is_visible():
        raise CatalogError("доставка по этому адресу недоступна")


def pyaterochka_catalog(page: Page, address: str) -> tuple[list[Offer], str]:
    prompt = page.get_by_text("Уточните адрес доставки", exact=True).filter(visible=True).first
    prompt.click()
    fill_store_address(page, address, page.locator("body"))
    assert_header_address(page.locator("header:visible"), address)
    cards = page.locator('a[href*="/product/"]:has(img[alt]):visible')
    cards.first.wait_for()
    complete = load_more(cards, page.get_by_role("button", name=re.compile(r"^Показать ещ[её]$", re.I)).first)
    rows = cards.evaluate_all(r"""cards => cards.flatMap(card => {
        const name = card.querySelector('img[alt]')?.alt ?? '';
        const label = card.innerText.replace(/\s+/g, ' ').trim();
        if (!name || /нет в наличии|только самовывоз|товар закончился/i.test(label)) return [];
        const amount = match => match ? match[1] + (match[2] ? '.' + match[2] : '') : '';
        const price = label.match(/(?:^|[ ₽])Цена\s*(\d+?)(?:[ ,.](\d{2}))?\s*₽/i);
        const oldPrice = label.match(/Старая цена\s*(\d+?)(?:[ ,.](\d{2}))?\s*₽/i);
        return [{name, url: card.href, price: amount(price), old_price: amount(oldPrice)}];
    })""")
    offers = parse_offers("Пятёрочка", rows, "5ka.ru")
    if rows and not offers:
        raise CatalogError("сайт показал товары, но цены не удалось прочитать")
    return offers, delivery_note(complete)


def lavka_catalog(page: Page, address: str) -> tuple[list[Offer], str]:
    skip = page.get_by_role("button", name="Пропустить", exact=True).filter(visible=True).first
    if skip.is_visible():
        skip.click()
    header = page.locator('[data-testid="header-address-selection-button"]:visible').first
    header.click()
    fill_store_address(page, address, page.locator("body"))
    assert_header_address(header, address)
    demo = page.get_by_text("Это демо-каталог", exact=False).filter(visible=True).first
    demo.wait_for(state="hidden")

    search = page.locator('[data-testid="search-input"]:visible').first
    search.fill("энергетик")
    search.press("Enter")
    results = page.locator('[data-testid="search-result"]:visible').first
    results.wait_for()
    search_cards = results.locator('[data-testid="product-card"]:visible')
    empty = results.get_by_text(re.compile(r"ничего не нашли|ничего не найдено", re.I))
    search_cards.first.or_(empty.first).first.wait_for()
    rows = search_cards.evaluate_all(r"""cards => cards.flatMap(card => {
        const title = (card.querySelector('h3, [data-testid="product-title"]')?.innerText ??
                       card.querySelector('[data-testid="product-snippet-thumb-image"]')?.alt ?? '')
                      .replace(/[\u00ad\u200b]/g, '');
        if (!/(энергет|adrenaline|red bull)/i.test(title) ||
            /нет в наличии|только самовывоз|товар закончился/i.test(card.innerText)) return [];
        const amount = id => card.querySelector('[data-testid="' + id + '"]')?.innerText.replace(/₽/g, '') ?? '';
        return [{
            name: title, url: card.closest('a[href]')?.href ?? card.querySelector('a[href]')?.href ?? '',
            price: amount('price-text'), old_price: amount('price-old-text')
        }];
    })""")
    offers = parse_offers("Яндекс Лавка", rows, "lavka.yandex.ru")
    if rows and not offers:
        raise CatalogError("сайт показал товары, но цены не удалось прочитать")
    return offers, delivery_note(True)


SOURCES = (
    ("Дикси", "https://dixy.ru/", dixy_catalog),
    ("METRO", "https://online.metro-cc.ru/", metro_catalog),
    ("Магнит", MAGNIT_CATEGORY, magnit_catalog),
    ("Пятёрочка", PYATEROCHKA_CATEGORY, pyaterochka_catalog),
    ("Яндекс Лавка", LAVKA_HOME, lavka_catalog),
)
