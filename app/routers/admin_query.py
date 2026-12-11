"""Normalize optional numeric filters submitted by native GET forms."""

from typing import Annotated

from pydantic import BeforeValidator


def _positive_id(value):
    try:
        number = int(value)
    except (ValueError, TypeError):
        return None
    return number if 0 < number <= 2**63 - 1 else None


def _page(value):
    return _positive_id(value) or 1


def _rating(value):
    number = _positive_id(value)
    return number if number in range(1, 6) else 0


FilterId = Annotated[int | None, BeforeValidator(_positive_id)]
PageNumber = Annotated[int, BeforeValidator(_page)]
ReviewRating = Annotated[int, BeforeValidator(_rating)]
