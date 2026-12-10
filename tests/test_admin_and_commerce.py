"""Administrative, promo, review, and final-unit integrity checks."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from uuid import uuid4

from PIL import Image
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Order, Product, ProductVariant, PromoCode, Review
from app.services.store import ShopError, cart_for, checkout, transition_order
from tests.test_store_http import add_to_cart, login, token


def test_admin_crud_photo_upload_and_validation(browser, monkeypatch, tmp_path):
    from app.core.settings import get_settings
    from app.models import MediaAsset, ProductImage

    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/products")
    create = browser.post(
        "/admin/brands/new",
        data={
            "csrf_token": csrf,
            "name": "Тестовый дом",
            "slug": "test-maison",
            "country": "Кыргызстан",
            "description": "Дом для тестирования",
            "status": "draft",
            "sort_order": "0",
        },
        follow_redirects=False,
    )
    assert create.status_code == 303, create.text[:500]
    with SessionLocal() as db:
        from app.models import Brand

        brand = db.scalar(select(Brand).where(Brand.slug == "test-maison"))
        assert brand is not None
        brand_id = brand.id
    edit = browser.post(
        f"/admin/brands/{brand_id}/edit",
        data={
            "csrf_token": csrf,
            "name": "Тестовый дом II",
            "slug": "test-maison",
            "status": "draft",
            "sort_order": "0",
        },
        follow_redirects=False,
    )
    assert edit.status_code == 303
    malicious_slug = browser.post(
        "/admin/products/1/edit",
        data={"csrf_token": csrf, "slug": "../../../templates/public/evil", "is_active": "on"},
    )
    assert malicious_slug.status_code == 200
    with SessionLocal() as db:
        assert db.get(Product, 1).slug == "test-perfume"
        # An inconsistent old record still cannot influence the uploaded filename.
        db.get(Product, 1).slug = "../../../templates/public/evil"
        db.commit()
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "media"))
    get_settings.cache_clear()
    photo = BytesIO()
    Image.new("RGB", (64, 64), (145, 116, 89)).save(photo, format="PNG")
    response = browser.post(
        "/admin/images/upload",
        data={"csrf_token": csrf, "product_id": 1, "alt_text": "Тестовый флакон"},
        files={"file": ("bottle.png", photo.getvalue(), "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:500]
    uploaded = list((tmp_path / "media" / "products").glob("*.webp"))
    assert len(uploaded) == 1
    assert len(uploaded[0].stem) == 32
    with SessionLocal() as db:
        image = db.scalar(select(ProductImage).where(ProductImage.media_asset_id.is_not(None)))
        assert image is not None
        assert image.media_asset_id == db.scalar(select(MediaAsset.id))
        assert image.path.startswith("/media/products/")
        assert image.is_primary is True
    bad = browser.post(
        "/admin/images/upload",
        data={"csrf_token": csrf, "product_id": 1},
        files={"file": ("fake.jpg", b"this is not an image" * 3, "image/jpeg")},
    )
    assert bad.status_code == 400


def test_coupon_is_snapshotted_and_cancellation_releases_use(browser):
    with SessionLocal() as db:
        db.add(
            PromoCode(
                code="WELCOME10",
                discount_type="percent",
                discount_value=10,
                min_subtotal_tyiyn=0,
                per_user_limit=1,
                usage_limit=3,
                used_count=0,
                is_active=True,
            )
        )
        db.commit()
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    assert (
        browser.post(
            "/cart/promo", data={"csrf_token": csrf, "code": "WELCOME10"}, follow_redirects=False
        ).status_code
        == 303
    )
    with SessionLocal() as db:
        totals = __import__("app.services.store", fromlist=["summary"]).summary(
            db, cart_for(db, 1, None)
        )
        assert totals["discount"] == 12_500
    order = checkout(
        user_id=1,
        guest_token=None,
        idempotency_key=uuid4().hex,
        recipient_name="Получатель",
        phone="+996 700 100 200",
        city="Бишкек",
        address="Улица Тест 1",
        delivery_method="courier",
        payment_method="cash",
    )
    assert order.total_tyiyn == 132_500
    with SessionLocal() as db:
        saved = db.get(Order, order.id)
        assert saved.items[0].discount_tyiyn == 12_500
        assert saved.items[0].line_total_tyiyn == 112_500
        assert saved.promo_code_snapshot == "WELCOME10"
    with SessionLocal() as db:
        transition_order(db, order.id, "cancelled", actor_id=1)
    with SessionLocal() as db:
        promo = db.scalar(select(PromoCode).where(PromoCode.code == "WELCOME10"))
        assert promo.used_count == 0


def test_review_only_after_delivery_and_single_review_can_be_edited(browser):
    csrf = login(browser)
    denied = browser.post(
        "/reviews",
        data={"csrf_token": csrf, "product_id": 1, "rating": 5, "text": "Очень красивый аромат"},
    )
    assert denied.status_code == 403
    add_to_cart(browser, csrf)
    order = checkout(
        user_id=1,
        guest_token=None,
        idempotency_key=uuid4().hex,
        recipient_name="Покупатель",
        phone="+996 700 100 100",
        city="Бишкек",
        address="Тест 1",
        delivery_method="pickup",
        payment_method="cash",
    )
    for status in ("confirmed", "processing", "shipped", "delivered"):
        with SessionLocal() as db:
            transition_order(db, order.id, status, actor_id=2, is_admin=True)
    first = browser.post(
        "/reviews",
        data={"csrf_token": csrf, "product_id": 1, "rating": 5, "text": "Очень красивый аромат"},
        follow_redirects=False,
    )
    assert first.status_code == 303
    second = browser.post(
        "/reviews",
        data={
            "csrf_token": csrf,
            "product_id": 1,
            "rating": 4,
            "text": "Поменял мнение спустя месяц",
        },
        follow_redirects=False,
    )
    assert second.status_code == 303
    with SessionLocal() as db:
        reviews = db.scalars(
            select(Review).where(Review.user_id == 1, Review.product_id == 1)
        ).all()
        assert len(reviews) == 1
        assert reviews[0].rating == 4
        assert reviews[0].is_approved is False


def test_last_unit_cannot_be_sold_twice(isolated_db):
    with SessionLocal() as db:
        db.get(ProductVariant, 1).stock = 1
        first_cart = cart_for(db, 1, None)
        second_cart = cart_for(db, 3, None)
        from app.models import CartItem

        db.add(CartItem(cart_id=first_cart.id, variant_id=1, quantity=1))
        db.add(CartItem(cart_id=second_cart.id, variant_id=1, quantity=1))
        db.commit()

    def buy(user_id):
        try:
            return checkout(
                user_id=user_id,
                guest_token=None,
                idempotency_key=uuid4().hex,
                recipient_name="Тест",
                phone="+996 700 100 100",
                city="Бишкек",
                address="Тест",
                delivery_method="pickup",
                payment_method="cash",
            ).id
        except ShopError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(buy, [1, 3])
    assert (a is None) != (b is None)
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 0
        assert (
            len(
                db.scalars(
                    select(Order).where(Order.id.in_([value for value in (a, b) if value]))
                ).all()
            )
            == 1
        )
