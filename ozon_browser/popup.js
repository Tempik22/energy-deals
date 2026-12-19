const collect = document.getElementById("collect");
const copy = document.getElementById("copy");
const clear = document.getElementById("clear");
const status = document.getElementById("status");

let offers = new Map(
    ((await chrome.storage.session.get("offers")).offers ?? []).map(offer => [offer.url, offer])
);
let busy = false;

function show(message = "") {
    status.textContent = message || (offers.size
        ? "Собрано товаров: " + offers.size + ". Можно добавить ещё с другой вкладки поиска."
        : "Откройте результаты поиска Ozon или карточку товара.");
    collect.disabled = busy;
    copy.disabled = busy || !offers.size;
    clear.disabled = busy || !offers.size;
}

collect.onclick = async () => {
    const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
    if (!tab?.id) return;
    const url = new URL(tab.url ?? "about:blank");
    if (!["www.ozon.ru", "ozon.ru"].includes(url.hostname)) {
        show("Откройте поиск или карточку на ozon.ru.");
        return;
    }

    busy = true;
    show("Читаем карточки с открытой страницы…");
    try {
        await chrome.scripting.executeScript({target: {tabId: tab.id}, files: ["collector.js"]});
        const [{result = []}] = await chrome.scripting.executeScript({
            target: {tabId: tab.id},
            func: async () => {
                const collected = new Map();
                const originalPosition = window.scrollY;
                for (let step = 0; step < 34; step++) {
                    for (const offer of globalThis.energyDealsCollectOzon()) collected.set(offer.url, offer);
                    const previous = window.scrollY;
                    if (location.pathname.startsWith("/product/")) break;
                    window.scrollBy(0, Math.max(500, window.innerHeight * .85));
                    await new Promise(resolve => setTimeout(resolve, 260));
                    if (window.scrollY === previous) {
                        await new Promise(resolve => setTimeout(resolve, 450));
                        if (window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 5) break;
                    }
                }
                window.scrollTo(0, originalPosition);
                return [...collected.values()];
            },
        });
        for (const offer of result) offers.set(offer.url, {...offer, capturedAt: new Date().toISOString()});
        await chrome.storage.session.set({offers: [...offers.values()]});
        busy = false;
        show(result.length ? "С этой вкладки: " + result.length + ". Всего собрано: " + offers.size + "."
            : "В открытой вкладке нет карточек, из которых удалось прочитать цену.");
    } catch {
        busy = false;
        show("Доступ к открытой вкладке недоступен. Проверьте, что на странице видны товары Ozon.");
    }
};

copy.onclick = async () => {
    try {
        await navigator.clipboard.writeText(JSON.stringify({format: "energy-deals-ozon", offers: [...offers.values()]}));
        show("Скопировано " + offers.size + ". Нажмите «Импорт из браузера» в приложении.");
    } catch {
        show("Не удалось записать подборку в буфер. Нажмите «Скопировать в приложение» ещё раз.");
    }
};

clear.onclick = async () => {
    offers.clear();
    await chrome.storage.session.remove("offers");
    show();
};

show();
