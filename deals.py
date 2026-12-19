from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re


@dataclass(frozen=True)
class Offer:
    source: str
    name: str
    price: Decimal
    old_price: Decimal | None
    url: str
    stock: int | None = None
    condition: str = ""
    pack_size: int = 1
    bank_price: Decimal | None = None
    other_price: Decimal | None = None

    @property
    def unit_price(self) -> Decimal:
        return self.price / self.pack_size

    def packs_for(self, quantity: int) -> int:
        return (quantity + self.pack_size - 1) // self.pack_size

    def total_for(self, quantity: int) -> Decimal:
        return self.price * self.packs_for(quantity)

    @property
    def discount(self) -> Decimal:
        if self.old_price is None:
            return Decimal(0)
        return (self.old_price - self.price) * 100 / self.old_price

    def matches_quantity(self, quantity: int) -> bool:
        return self.stock is None or self.stock >= self.packs_for(quantity)


@dataclass
class Catalog:
    source: str
    offers: list[Offer]
    status: str
    delivery_note: str = ""


def price_from_text(text: str) -> Decimal | None:
    digits = re.sub(r"\s+", "", text).replace(",", ".")
    try:
        price = Decimal(digits)
    except InvalidOperation:
        return None
    if not price.is_finite() or price <= 0:
        return None
    return price


def sort_offers(offers: list[Offer], quantity: int, by_discount: bool, by_total: bool = False) -> list[Offer]:
    available = (offer for offer in offers if offer.matches_quantity(quantity))
    if by_total:
        return sorted(available, key=lambda offer: (
            offer.total_for(quantity), offer.packs_for(quantity) * offer.pack_size, offer.unit_price, offer.name
        ))
    if by_discount:
        return sorted(available, key=lambda offer: (-offer.discount, offer.unit_price, offer.name))
    return sorted(available, key=lambda offer: (offer.unit_price, offer.total_for(quantity), -offer.discount, offer.name))


def rubles(price: Decimal) -> str:
    rounded = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded:,.2f}".replace(",", " ").replace(".", ",") + " ₽"
