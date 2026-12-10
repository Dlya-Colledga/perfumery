"""Validate form payloads before they reach transactional services."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RegistrationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False)

    first_name: str = Field(min_length=2, max_length=80)
    last_name: str = Field(default="", max_length=80)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=10, max_length=256)
    password_confirm: str

    @field_validator("first_name", "last_name", mode="before")
    @classmethod
    def clean_names(cls, value: str):
        return value.strip()

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str):
        address = value.strip().casefold()
        if not re.fullmatch(r"[^\s@]{1,64}@[^\s@.]+(?:\.[^\s@.]+)+", address):
            raise ValueError("Укажите действительный email")
        return address

    @model_validator(mode="after")
    def passwords_match(self):
        if self.password != self.password_confirm:
            raise ValueError("Пароли не совпадают")
        return self


class CheckoutInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    recipient_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=7, max_length=25)
    city: str = Field(min_length=2, max_length=100)
    address: str = Field(default="", max_length=300)
    delivery_method: Literal["pickup", "courier"]
    payment_method: Literal["cash", "demo_online"]
    comment: str = Field(default="", max_length=1000)

    @field_validator("phone")
    @classmethod
    def phone_number(cls, value: str):
        if not re.fullmatch(r"\+?[\d\s()\-]{7,25}", value):
            raise ValueError("Укажите действительный номер телефона")
        return value

    @model_validator(mode="after")
    def courier_needs_address(self):
        if self.delivery_method == "courier" and not self.address.strip():
            raise ValueError("Укажите адрес курьерской доставки")
        return self


class FinderInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    category: str = ""
    family: str = ""
    occasion: str = ""
    season: str = ""
    intensity: str = ""
    budget: int | None = Field(default=None, ge=0)

    @field_validator("category")
    @classmethod
    def valid_category(cls, value: str):
        if value and value not in {"men", "women", "unisex", "male", "female"}:
            raise ValueError("Некорректная категория")
        return value

    @field_validator("intensity")
    @classmethod
    def valid_intensity(cls, value: str):
        if value and value not in {"1", "3", "5", "light", "medium", "strong"}:
            raise ValueError("Некорректная интенсивность")
        return value
