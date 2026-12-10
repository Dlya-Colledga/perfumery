"""SQLAlchemy 2 domain models for catalog, customers, checkout and administration.

All money fields are integer Kyrgyz tyiyn (1 KGS = 100 tyiyn).
Archived products, variants and users remain referenced by historical orders.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        server_default=func.current_timestamp(),
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('customer', 'admin')", name="role_valid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254, collation="NOCASE"), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    phone: Mapped[str | None] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, default="customer", server_default="customer"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )

    sessions: Mapped[list["Session"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    orders: Mapped[list["Order"]] = relationship(back_populates="user")
    favorites: Mapped[list["Favorite"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    reviews: Mapped[list["Review"]] = relationship(back_populates="user")


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    csrf_token: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.current_timestamp()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship(back_populates="sessions")


class Brand(TimestampMixin, Base):
    __tablename__ = "brands"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String(140), nullable=False, unique=True)
    country: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    logo_path: Mapped[str | None] = mapped_column(String(512))

    products: Mapped[list["Product"]] = relationship(back_populates="brand")


class Category(TimestampMixin, Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(140), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    products: Mapped[list["Product"]] = relationship(back_populates="category")


class FragranceFamily(Base):
    __tablename__ = "fragrance_families"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(140), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    products: Mapped[list["Product"]] = relationship(back_populates="family")


class FragranceNote(Base):
    __tablename__ = "fragrance_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(140), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    products: Mapped[list["ProductNote"]] = relationship(back_populates="note")


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("intensity BETWEEN 1 AND 5", name="intensity_valid"),
        CheckConstraint("gender IN ('female', 'male', 'unisex')", name="gender_valid"),
        Index("ix_products_catalog", "is_active", "category_id", "brand_id"),
        Index("ix_products_filters", "family_id", "gender", "intensity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id", ondelete="RESTRICT"), index=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    family_id: Mapped[int | None] = mapped_column(
        ForeignKey("fragrance_families.id", ondelete="SET NULL"), index=True
    )
    concentration: Mapped[str] = mapped_column(String(40), nullable=False, default="EDP")
    gender: Mapped[str] = mapped_column(String(16), nullable=False, default="unisex")
    season: Mapped[str] = mapped_column(String(40), nullable=False, default="all")
    occasion: Mapped[str] = mapped_column(String(40), nullable=False, default="daily")
    intensity: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    is_featured: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    brand: Mapped["Brand"] = relationship(back_populates="products", lazy="selectin")
    category: Mapped["Category"] = relationship(back_populates="products", lazy="selectin")
    family: Mapped["FragranceFamily | None"] = relationship(
        back_populates="products", lazy="selectin"
    )
    variants: Mapped[list["ProductVariant"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariant.volume_ml",
        lazy="selectin",
    )
    images: Mapped[list["ProductImage"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductImage.sort_order",
        lazy="selectin",
    )
    notes: Mapped[list["ProductNote"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", lazy="selectin"
    )
    reviews: Mapped[list["Review"]] = relationship(back_populates="product")

    @property
    def image_url(self) -> str:
        """Preferred locally hosted photo for catalog templates."""
        if self.images:
            image = next((item for item in self.images if item.is_primary), self.images[0])
            return image.path
        return f"/static/images/products/{self.slug}.webp"

    @property
    def price_tiyn(self) -> int:
        """Minimum active SKU price, in integer tyiyn."""
        return min(
            (variant.price_tyiyn for variant in self.variants if variant.is_active),
            default=0,
        )

    @property
    def price_tyiyn(self) -> int:
        """Alias with the same spelling as the database money columns."""
        return self.price_tiyn

    @property
    def in_stock(self) -> bool:
        return any(variant.is_active and variant.stock > 0 for variant in self.variants)

    @property
    def volume_ml(self) -> int:
        return min(
            (variant.volume_ml for variant in self.variants if variant.is_active),
            default=0,
        )

    @property
    def is_new(self) -> bool:
        created = self.created_at
        if created is None:
            return False
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        return created >= utcnow() - timedelta(days=30)


class ProductVariant(TimestampMixin, Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        CheckConstraint("volume_ml > 0", name="volume_positive"),
        CheckConstraint("price_tyiyn > 0", name="price_positive"),
        CheckConstraint("stock >= 0", name="stock_nonnegative"),
        CheckConstraint(
            "compare_at_price_tyiyn IS NULL OR compare_at_price_tyiyn >= price_tyiyn",
            name="compare_price_valid",
        ),
        UniqueConstraint("product_id", "volume_ml", name="uq_variant_product_volume"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    volume_ml: Mapped[int] = mapped_column(Integer, nullable=False)
    price_tyiyn: Mapped[int] = mapped_column(Integer, nullable=False)
    compare_at_price_tyiyn: Mapped[int | None] = mapped_column(Integer)
    stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )

    product: Mapped["Product"] = relationship(back_populates="variants")


class ProductImage(Base):
    __tablename__ = "product_images"
    __table_args__ = (UniqueConstraint("product_id", "sort_order", name="uq_product_image_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    alt_text: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    product: Mapped["Product"] = relationship(back_populates="images")


class ProductNote(Base):
    __tablename__ = "product_notes"
    __table_args__ = (
        CheckConstraint("phase IN ('top', 'heart', 'base')", name="phase_valid"),
        CheckConstraint("sort_order >= 0", name="sort_nonnegative"),
    )

    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    note_id: Mapped[int] = mapped_column(
        ForeignKey("fragrance_notes.id", ondelete="RESTRICT"), primary_key=True
    )
    phase: Mapped[str] = mapped_column(String(12), primary_key=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    product: Mapped["Product"] = relationship(back_populates="notes")
    note: Mapped["FragranceNote"] = relationship(back_populates="products")


class Cart(TimestampMixin, Base):
    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint(
            "(user_id IS NOT NULL AND guest_token IS NULL) OR "
            "(user_id IS NULL AND guest_token IS NOT NULL)",
            name="cart_owner_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    guest_token: Mapped[str | None] = mapped_column(String(128), unique=True)
    promo_code_id: Mapped[int | None] = mapped_column(
        ForeignKey("promo_codes.id", ondelete="SET NULL")
    )
    promo_code: Mapped["PromoCode | None"] = relationship()
    items: Mapped[list["CartItem"]] = relationship(
        back_populates="cart", cascade="all, delete-orphan"
    )


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "variant_id", name="uq_cart_variant"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="quantity_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), index=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    cart: Mapped["Cart"] = relationship(back_populates="items")
    variant: Mapped["ProductVariant"] = relationship()


class Favorite(Base):
    __tablename__ = "favorites"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.current_timestamp()
    )
    user: Mapped["User"] = relationship(back_populates="favorites")
    product: Mapped["Product"] = relationship()


class PromoCode(TimestampMixin, Base):
    __tablename__ = "promo_codes"
    __table_args__ = (
        CheckConstraint("discount_type IN ('percent', 'fixed')", name="discount_type_valid"),
        CheckConstraint(
            "(discount_type = 'percent' AND discount_value BETWEEN 1 AND 100) OR "
            "(discount_type = 'fixed' AND discount_value > 0)",
            name="discount_value_valid",
        ),
        CheckConstraint("min_subtotal_tyiyn >= 0", name="min_subtotal_valid"),
        CheckConstraint("used_count >= 0", name="used_count_valid"),
        CheckConstraint("usage_limit IS NULL OR usage_limit > 0", name="usage_limit_valid"),
        CheckConstraint("per_user_limit > 0", name="per_user_limit_valid"),
        CheckConstraint(
            "max_discount_tyiyn IS NULL OR max_discount_tyiyn > 0",
            name="max_discount_valid",
        ),
        CheckConstraint(
            "expires_at IS NULL OR starts_at IS NULL OR expires_at > starts_at",
            name="date_range_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(48), nullable=False, unique=True)
    discount_type: Mapped[str] = mapped_column(String(12), nullable=False)
    discount_value: Mapped[int] = mapped_column(Integer, nullable=False)
    min_subtotal_tyiyn: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_discount_tyiyn: Mapped[int | None] = mapped_column(Integer)
    usage_limit: Mapped[int | None] = mapped_column(Integer)
    per_user_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    usages: Mapped[list["PromoCodeUsage"]] = relationship(back_populates="promo_code")


class Order(TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("subtotal_tyiyn >= 0", name="subtotal_nonnegative"),
        CheckConstraint("discount_tyiyn >= 0", name="discount_nonnegative"),
        CheckConstraint("delivery_fee_tyiyn >= 0", name="delivery_nonnegative"),
        CheckConstraint("total_tyiyn >= 0", name="total_nonnegative"),
        CheckConstraint("discount_tyiyn <= subtotal_tyiyn", name="discount_within_subtotal"),
        CheckConstraint(
            "payment_status IN ('demo_pending', 'demo_paid', 'cash_on_delivery')",
            name="payment_status_valid",
        ),
        CheckConstraint(
            "total_tyiyn = subtotal_tyiyn - discount_tyiyn + delivery_fee_tyiyn",
            name="total_matches_parts",
        ),
        Index("ix_orders_user_created", "user_id", "created_at"),
        Index("ix_orders_status_created", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str | None] = mapped_column(String(48), unique=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    customer_email: Mapped[str] = mapped_column(String(254), nullable=False)
    recipient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    delivery_address: Mapped[str] = mapped_column(String(500), nullable=False)
    delivery_city: Mapped[str] = mapped_column(String(100), nullable=False, default="Бишкек")
    delivery_method: Mapped[str] = mapped_column(String(24), nullable=False, default="courier")
    payment_method: Mapped[str] = mapped_column(
        String(32), nullable=False, default="cash_on_delivery"
    )
    payment_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="cash_on_delivery", server_default="cash_on_delivery"
    )
    customer_comment: Mapped[str | None] = mapped_column(Text)
    subtotal_tyiyn: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_tyiyn: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    delivery_fee_tyiyn: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_tyiyn: Mapped[int] = mapped_column(Integer, nullable=False)
    promo_code_id: Mapped[int | None] = mapped_column(
        ForeignKey("promo_codes.id", ondelete="SET NULL")
    )
    promo_code_snapshot: Mapped[str | None] = mapped_column(String(48))
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped["User | None"] = relationship(back_populates="orders")
    promo_code: Mapped["PromoCode | None"] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", lazy="selectin"
    )
    history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusHistory.created_at",
        lazy="selectin",
    )

    @property
    def status_history(self) -> list["OrderStatusHistory"]:
        """Convenience alias for callers using the explicit history name."""
        return self.history


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("volume_ml > 0", name="volume_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_tyiyn >= 0", name="unit_price_nonnegative"),
        CheckConstraint("discount_tyiyn >= 0", name="discount_nonnegative"),
        CheckConstraint(
            "line_total_tyiyn = unit_price_tyiyn * quantity - discount_tyiyn",
            name="line_total_matches_parts",
        ),
        CheckConstraint(
            "discount_tyiyn <= unit_price_tyiyn * quantity", name="discount_within_line"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand_name: Mapped[str] = mapped_column(String(120), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    volume_ml: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_tyiyn: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_tyiyn: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    line_total_tyiyn: Mapped[int] = mapped_column(Integer, nullable=False)

    order: Mapped["Order"] = relationship(back_populates="items")
    variant: Mapped["ProductVariant | None"] = relationship()


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    old_status: Mapped[str | None] = mapped_column(String(16))
    new_status: Mapped[str] = mapped_column(String(16), nullable=False)
    changed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    comment: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.current_timestamp()
    )

    order: Mapped["Order"] = relationship(back_populates="history")


class Review(TimestampMixin, Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("user_id", "product_id", name="uq_review_user_product"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str | None] = mapped_column(String(160))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    is_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    user: Mapped["User"] = relationship(back_populates="reviews")
    product: Mapped["Product"] = relationship(back_populates="reviews")


class PromoCodeUsage(Base):
    __tablename__ = "promo_code_usages"
    __table_args__ = (CheckConstraint("discount_tyiyn >= 0", name="discount_nonnegative"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    promo_code_id: Mapped[int] = mapped_column(
        ForeignKey("promo_codes.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), unique=True)
    discount_tyiyn: Mapped[int] = mapped_column(Integer, nullable=False)
    used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.current_timestamp()
    )

    promo_code: Mapped["PromoCode"] = relationship(back_populates="usages")
    order: Mapped["Order"] = relationship()
