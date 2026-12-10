"""Finder is deterministic and never advertises unavailable options."""

from dataclasses import dataclass

from app.services.recommendations import recommend


@dataclass
class Variant:
    price_tyiyn: int
    stock: int


@dataclass
class Family:
    slug: str


@dataclass
class Category:
    slug: str


@dataclass
class Product:
    slug: str
    family: Family
    category: Category
    season: str
    occasion: str
    intensity: str
    variants: list[Variant]


def test_finder_excludes_expensive_and_unavailable_products():
    products = [
        Product(
            "match",
            Family("woody"),
            Category("unisex"),
            "winter",
            "evening",
            "strong",
            [Variant(100_000, 3)],
        ),
        Product(
            "expensive",
            Family("woody"),
            Category("unisex"),
            "winter",
            "evening",
            "strong",
            [Variant(500_000, 2)],
        ),
        Product(
            "empty",
            Family("woody"),
            Category("unisex"),
            "winter",
            "evening",
            "strong",
            [Variant(100_000, 0)],
        ),
    ]
    answers = dict(
        family="woody",
        category="unisex",
        season="winter",
        occasion="evening",
        intensity="strong",
        budget=150_000,
    )
    result = recommend(products, answers)
    assert [item.product.slug for item in result] == ["match"]
    assert result[0].match_percent == 100


def test_finder_is_deterministic_and_weighted():
    products = [
        Product(
            "a", Family("fresh"), Category("male"), "summer", "daily", "light", [Variant(100, 1)]
        )
    ]
    criteria = dict(
        family="woody",
        category="male",
        season="summer",
        occasion="daily",
        intensity="light",
        budget=100,
    )
    left = recommend(products, criteria)
    right = recommend(products, criteria)
    assert left == right
    assert left[0].match_percent == 70
