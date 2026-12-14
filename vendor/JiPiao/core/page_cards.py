"""Project only visible flight-card fields; no account text or cookies."""
from .flight_details import money


def read_cards(page, platform, international=False):
    if platform == "ctrip":
        selector, times, price, symbol = ('[class*="FlightListCard_commonCardBox__"]', '[class*="ListCardTime_time__"]', '[class*="PriceComponent_price__"]', '[class*="PriceComponent_currency-symbol__"]')
    else:
        selector, times, price, symbol = ('.f-dir[data-findex], .f-trans', '.time', '.price-num', '.psign')
    if international and platform=="ctrip":
        selector = '[class*="InterCardContent_CardContentContainer__"]'
    cards = page.locator(selector).evaluate_all("""(elements, selectors) => elements.map(card => {
        const text = card.innerText || '';
        const stopover = /经停/.test(text);
        const connecting = /中转|(^|\\n)转(\\n|$)/.test(text);
        return {
            times: Array.from(card.querySelectorAll(selectors.times)).map(e => ((e.innerText || '').match(/\\d{2}:\\d{2}/) || [''])[0]),
            price: (card.querySelector(selectors.price)?.innerText || '').trim(),
            displayed_prices: Array.from(card.querySelectorAll(selectors.price)).map(e => (e.innerText || '').trim()).concat(
                selectors.platform === 'tongcheng' ? Array.from((card.querySelector('.flight-price, .f-2-r .c-htheme')?.innerText || '').matchAll(/[¥￥]\\s*(\\d+(?:,\\d{3})*(?:\\.\\d{1,2})?)/g)).map(m=>m[1]) : []),
            currency_symbol: (card.querySelector(selectors.symbol)?.innerText || '').trim(),
            flight_numbers: text.match(/\\b[A-Z0-9]{2}\\d{2,5}\\b/g) || [],
            itinerary_type: connecting ? 'connecting' : stopover ? 'stopover' : 'nonstop',
            is_direct: !connecting && !stopover,
            transfer_label: (card.querySelector('.stop-w, [class*="InterTransitLineArrow_boxContainer__"]')?.innerText || '').trim(),
            arrival_day_label: (text.match(/\\d{1,2}月\\d{1,2}日/) || [])[0] || '',
            arrival_day_offset: Number((text.match(/\\+(\\d+)天/) || [])[1] || 0),
            unavailable: /售罄|无票|已取消/.test(text)
        };
    })""", {"times": times, "price": price, "symbol": symbol, "platform":platform})
    for card in cards:
        value = money(card.pop("price").replace(",", ""))
        card["price_minor"] = int(round(value * 100)) if value is not None else None
        card["displayed_prices_minor"] = [int(round(v * 100)) for x in card.pop("displayed_prices") if (v:=money(x.replace(",", ""))) is not None]
        card["stops"] = 0 if card["is_direct"] else None
    return cards


def collect_cards(page, platform, max_steps=36, international=False):
    """Continuous viewport steps avoid skipping virtualized rows between snapshots."""
    cards = {}
    unchanged_steps = 0
    for _ in range(max_steps):
        previous = len(cards)
        values = read_cards(page, platform, international=international)
        for card in values:
            key = (tuple(card["times"]), tuple(card["flight_numbers"]), card["price_minor"], card["itinerary_type"])
            cards[key] = card
        unchanged_steps = unchanged_steps + 1 if len(cards) == previous else 0
        if unchanged_steps >= 3:
            break
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(250)
    page.mouse.wheel(0, -40000)
    page.wait_for_timeout(350)
    return list(cards.values())
