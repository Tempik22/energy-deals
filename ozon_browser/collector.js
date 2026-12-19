globalThis.energyDealsCollectOzon = function collectOzonDocument() {
    const money = /^\d[\d \u00a0\u2009\u202f]*(?:[.,]\d{1,2})?\s*₽$/;
    const bankLabel = /^с\s+(?:банками|(?:ozon|озон)\s*картой)(?:\s|$)/i;
    const otherLabel = /^(?:с другими банками|без (?:ozon\s*карты|карты\s*(?:ozon|озон)))(?:\s|$)/i;
    const energy = /энергетик|энергетическ|тонизирующ|ягуар|jaguar|power torr|tornado max/i;
    const unrelated = /(?<!без)алкогольн|лимонад|изотоник|электролит|таблетк|капсул|порошок|сироп|энергетическ\w* гель|смесь для приготовления/i;
    const sold = /нет в наличии|товар закончился|узнать о поступлении/i;

    function isVisible(element) {
        if (!element.getClientRects().length) return false;
        const style = getComputedStyle(element);
        return style.visibility !== "hidden" && style.display !== "none";
    }

    function productLink(value) {
        const url = new URL(value, location.href);
        if (!["www.ozon.ru", "ozon.ru"].includes(url.hostname)) return null;
        const id = url.pathname.match(/^\/product\/(?:[^/]+-)?(\d+)\/?$/)?.[1];
        return id ? {id, url: "https://www.ozon.ru" + url.pathname.replace(/\/?$/, "/")} : null;
    }

    function priceNodes(scope) {
        return [...scope.querySelectorAll("span, div, p, strong, s, del, ins")]
            .filter(node => isVisible(node) && money.test(node.textContent.trim()))
            .filter(node => ![...node.children].some(child => money.test(child.textContent.trim())));
    }

    function crossedOut(node, scope) {
        for (let current = node; current; current = current.parentElement) {
            if (current.matches("s, del") || getComputedStyle(current).textDecorationLine.includes("line-through")) {
                return true;
            }
            if (current === scope) break;
        }
        return false;
    }

    function findLabelledPrice(scope, labelPattern) {
        const labels = [...scope.querySelectorAll("span, div, p")].filter(node =>
            isVisible(node) && node.childElementCount === 0 && labelPattern.test(node.textContent.trim())
        );
        for (const label of labels) {
            for (let node = label.parentElement; node && scope.contains(node); node = node.parentElement) {
                const competingLabels = [...node.querySelectorAll("span, div, p")].some(other =>
                    other.childElementCount === 0 &&
                    (bankLabel.test(other.textContent.trim()) || otherLabel.test(other.textContent.trim())) &&
                    !labelPattern.test(other.textContent.trim())
                );
                if (competingLabels) break;
                const price = priceNodes(node).find(item => !crossedOut(item, node));
                if (price) return price.textContent.trim();
                if (node === scope) break;
            }
        }
        return "";
    }

    function prices(scope) {
        const amounts = priceNodes(scope);
        return {
            listedPrice: amounts.find(item => !crossedOut(item, scope))?.textContent.trim() ?? "",
            oldPrice: amounts.find(item => crossedOut(item, scope))?.textContent.trim() ?? "",
            bankPrice: findLabelledPrice(scope, bankLabel),
            otherPrice: findLabelledPrice(scope, otherLabel),
            unitPrice: (scope.innerText.match(/([\d\u00a0\u2009\u202f ]+(?:[.,]\d{1,2})?)\s*₽\s*(?:за|\/)\s*(?:1\s*)?шт/i)?.[1] ?? "").trim(),
        };
    }

    function packSize() {
        const label = /^(?:единиц в одном товаре|количество в упаковке|штук в упаковке)\s*:?$/i;
        const nodes = [...document.querySelectorAll("dt, span, div")].filter(node =>
            node.childElementCount === 0 && label.test(node.textContent.trim())
        );
        for (const node of nodes) {
            const related = [node.nextElementSibling, node.parentElement?.nextElementSibling];
            for (const entry of related) {
                const match = entry?.textContent.trim().match(/^([1-9]\d{0,2})(?:\s*шт\.?)?$/i);
                if (match) return Number(match[1]);
            }
        }
        return null;
    }

    const path = productLink(location.href);
    if (path) {
        const title = document.querySelector("main h1, h1")?.textContent.trim()
            || document.querySelector('meta[property="og:title"]')?.content.split(" купить на OZON")[0]
            || "";
        if (!title || unrelated.test(title)) return [];
        if (!energy.test(title) && ![...document.querySelectorAll("nav, [data-widget*=Bread]")].some(node =>
            /энергетические напитки/i.test(node.textContent)
        )) return [];
        const scope = document.querySelector('[data-widget="webPrice"], [data-widget="webProductPrice"], [data-widget*="ProductPrice"]');
        if (!scope || sold.test(scope.innerText)) return [];
        const offer = prices(scope);
        return offer.listedPrice ? [{...offer, url: path.url, name: title, packSize: packSize()}] : [];
    }

    const grids = [...document.querySelectorAll('[data-widget="searchResultsV2"], [data-widget="tileGridDesktop"]')];
    const scopes = grids.length ? grids : [document.querySelector("main") ?? document.body];
    const results = new Map();
    for (const scope of scopes) {
        for (const link of scope.querySelectorAll('a[href*="/product/"]')) {
            const item = productLink(link.href);
            const title = link.getAttribute("title") || link.innerText.trim();
            if (!item || !title || !energy.test(title) || unrelated.test(title) || results.has(item.id)) continue;
            let tile = link;
            for (let depth = 0; tile && depth < 8; depth++, tile = tile.parentElement) {
                if (tile === scope || [...tile.querySelectorAll('a[href*="/product/"]')].some(other =>
                    productLink(other.href)?.id !== item.id
                )) break;
                if (sold.test(tile.innerText)) break;
                const fields = prices(tile);
                if (fields.listedPrice) {
                    results.set(item.id, {...fields, url: item.url, name: title});
                    break;
                }
            }
        }
    }
    return [...results.values()];
};
