"""Public storefront and deterministic perfume discovery."""

from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.dependencies import csrf_protect, render
from app.models import (
    Brand,
    Category,
    FragranceFamily,
    MediaAsset,
    OrderItem,
    Product,
    ProductNote,
    ProductVariant,
    Review,
)
from app.schemas.forms import FinderInput
from app.services.content import (
    active_banners,
    collection_products,
    home_settings,
    offer_products,
    public_link,
    public_product_conditions,
    published_collections,
    published_pages,
    random_home_editorial_photos,
    render_content,
)
from app.services.media import MediaError, safe_path
from app.services.recommendations import recommend

router = APIRouter(tags=["catalog"])
Db = Annotated[Session, Depends(get_db)]


def _products_query():
    return (
        select(Product)
        .options(
            selectinload(Product.brand),
            selectinload(Product.category),
            selectinload(Product.family),
            selectinload(Product.variants),
            selectinload(Product.images),
            selectinload(Product.notes).selectinload(ProductNote.note),
        )
        .where(*public_product_conditions())
    )


@router.get("/")
def home(request: Request, db: Db):
    featured = db.scalars(_products_query().where(Product.is_featured.is_(True)).limit(8)).all()
    if not featured:
        featured = db.scalars(_products_query().limit(8)).all()
    new_products = db.scalars(_products_query().order_by(Product.created_at.desc()).limit(8)).all()
    brands = db.scalars(
        select(Brand)
        .where(Brand.status == "published")
        .order_by(Brand.sort_order, Brand.name)
        .limit(10)
    ).all()
    settings = home_settings(db)
    hero_asset = None
    hero_id = request.state.site_settings.get("ui.hero_media_id", "")
    if hero_id.isdecimal():
        hero_asset = db.get(MediaAsset, int(hero_id))
        if hero_asset:
            try:
                if not safe_path(hero_asset.storage_key).is_file():
                    hero_asset = None
            except MediaError:
                hero_asset = None
    collections = published_collections(db)
    offer_collection = next(
        (c for c in collections if str(c.id) == settings["offers_collection"]), None
    )
    response = render(
        request,
        "public/index.html",
        cms=settings,
        hero_asset=hero_asset,
        editorial_photos=random_home_editorial_photos(db),
        public_link=public_link,
        home_banners=active_banners(db, "home"),
        offer_banners=active_banners(db, "offers"),
        bottom_banners=active_banners(db, "bottom"),
        collections=collections,
        pages=published_pages(db),
        featured=featured,
        featured_products=featured,
        new_arrivals=new_products,
        new_products=new_products,
        brands=brands,
        offers=offer_products(db, offer_collection),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/catalog")
def catalog(
    request: Request,
    db: Db,
    q: str = "",
    brand: str = "",
    category: str = "",
    gender: str = "",
    family: str = "",
    concentration: str = "",
    season: str = "",
    volume: str = "",
    min_price: str = "",
    max_price: str = "",
    in_stock: bool = False,
    rating: str = "",
    sort: str = "popular",
    page: int = Query(1, ge=1),
):
    def numeric(raw: str, label: str, max_value: int = 1000000) -> int | None:
        if not raw.strip():
            return None
        try:
            number = int(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Неверное значение: {label}") from exc
        if not 0 <= number <= max_value:
            raise HTTPException(status_code=400, detail=f"Неверное значение: {label}")
        return number

    volume = numeric(volume, "объём", 1000)
    min_price = numeric(min_price, "цена от")
    max_price = numeric(max_price, "цена до")
    rating = numeric(rating, "рейтинг", 5)

    price_sq = (
        select(func.min(ProductVariant.price_tyiyn))
        .where(ProductVariant.product_id == Product.id, ProductVariant.is_active.is_(True))
        .correlate(Product)
        .scalar_subquery()
    )
    rating_sq = (
        select(func.coalesce(func.avg(Review.rating), 0))
        .where(Review.product_id == Product.id, Review.is_approved.is_(True))
        .correlate(Product)
        .scalar_subquery()
    )
    sold_sq = (
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(ProductVariant, OrderItem.variant_id == ProductVariant.id)
        .where(ProductVariant.product_id == Product.id)
        .correlate(Product)
        .scalar_subquery()
    )
    query = _products_query()
    if q.strip():
        pattern = f"%{q.strip()[:100].casefold()}%"
        query = query.join(Brand).where(
            or_(
                func.unicode_lower(Product.name).like(pattern),
                func.unicode_lower(Brand.name).like(pattern),
            )
        )
    if brand:
        query = query.where(
            Product.brand_id == select(Brand.id).where(Brand.slug == brand).scalar_subquery()
        )
    if category:
        query = query.where(
            Product.category_id
            == select(Category.id).where(Category.slug == category).scalar_subquery()
        )
    if gender:
        query = query.where(Product.gender == gender)
    if family:
        query = query.where(
            Product.family_id
            == select(FragranceFamily.id).where(FragranceFamily.slug == family).scalar_subquery()
        )
    if concentration:
        query = query.where(Product.concentration == concentration)
    if season:
        query = query.where(or_(Product.season == season, Product.season == "all"))
    if volume:
        query = query.where(
            exists().where(
                ProductVariant.product_id == Product.id,
                ProductVariant.volume_ml == volume,
                ProductVariant.is_active.is_(True),
            )
        )
    if in_stock:
        query = query.where(
            exists().where(
                ProductVariant.product_id == Product.id,
                ProductVariant.is_active.is_(True),
                ProductVariant.stock > 0,
            )
        )
    if min_price is not None:
        query = query.where(price_sq >= min_price * 100)
    if max_price is not None:
        query = query.where(price_sq <= max_price * 100)
    if rating:
        query = query.where(rating_sq >= rating)
    ordering = {
        "popular": sold_sq.desc(),
        "new": Product.created_at.desc(),
        "price_asc": price_sq.asc(),
        "price_desc": price_sq.desc(),
        "rating": rating_sq.desc(),
    }
    sort = sort if sort in ordering else "popular"
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    page_size = 12
    pages = max(1, ceil(total / page_size))
    page = min(page, pages)
    products = db.scalars(
        query.order_by(ordering[sort], Product.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    filters = {
        "q": q,
        "brand": brand,
        "category": category,
        "gender": gender,
        "family": family,
        "concentration": concentration,
        "season": season,
        "volume": volume,
        "min_price": min_price,
        "max_price": max_price,
        "in_stock": in_stock,
        "rating": rating,
        "sort": sort,
    }
    context = dict(
        products=products,
        brands=db.scalars(
            select(Brand).where(Brand.status == "published").order_by(Brand.sort_order, Brand.name)
        ).all(),
        categories=db.scalars(
            select(Category)
            .where(Category.status == "published")
            .order_by(Category.sort_order, Category.name)
        ).all(),
        families=db.scalars(select(FragranceFamily).order_by(FragranceFamily.name)).all(),
        filters=filters,
        total=total,
        page=page,
        pages=pages,
        pagination={"page": page, "pages": pages, "total": total},
    )
    if request.headers.get("hx-request") == "true":
        return render(request, "public/_catalog_results.html", **context)
    return render(request, "public/catalog.html", **context)


@router.get("/product/{slug}")
def product_detail(request: Request, db: Db, slug: str):
    product = db.scalar(_products_query().where(Product.slug == slug))
    if product is None:
        raise HTTPException(status_code=404, detail="Аромат не найден")
    reviews = db.scalars(
        select(Review)
        .where(Review.product_id == product.id, Review.is_approved.is_(True))
        .options(selectinload(Review.user))
        .order_by(Review.created_at.desc())
    ).all()
    avg_rating = round(sum(review.rating for review in reviews) / len(reviews), 1) if reviews else 0
    rating_distribution = {score: sum(r.rating == score for r in reviews) for score in range(1, 6)}
    related = db.scalars(
        _products_query()
        .where(Product.id != product.id, Product.family_id == product.family_id)
        .limit(4)
    ).all()
    return render(
        request,
        "public/product.html",
        product=product,
        variants=product.variants,
        images=product.images,
        notes=product.notes,
        reviews=reviews,
        rating=avg_rating,
        rating_distribution=rating_distribution,
        related=related,
    )


@router.get("/brands")
def brands(request: Request, db: Db):
    all_brands = db.scalars(
        select(Brand).where(Brand.status == "published").order_by(Brand.sort_order, Brand.name)
    ).all()
    return render(request, "public/brands.html", brands=all_brands)


@router.get("/brands/{slug}")
def brand_page(request: Request, db: Db, slug: str):
    brand = db.scalar(select(Brand).where(Brand.slug == slug, Brand.status == "published"))
    if brand is None:
        raise HTTPException(status_code=404, detail="Бренд не найден")
    products = db.scalars(_products_query().where(Product.brand_id == brand.id)).all()
    return render(request, "public/brand.html", brand=brand, products=products)


def _finder_view(request: Request, db: Session, **ctx):
    return render(
        request,
        "public/finder.html",
        families=db.scalars(select(FragranceFamily).order_by(FragranceFamily.name)).all(),
        categories=db.scalars(
            select(Category)
            .where(Category.status == "published")
            .order_by(Category.sort_order, Category.name)
        ).all(),
        **ctx,
    )


@router.get("/fragrance-finder")
@router.get("/finder")
def finder(request: Request, db: Db):
    return _finder_view(request, db)


@router.post("/finder", dependencies=[Depends(csrf_protect)])
def finder_results(
    request: Request,
    db: Db,
    gender: Annotated[str, Form()] = "",
    category: Annotated[str, Form()] = "",
    family: Annotated[str, Form()] = "",
    occasion: Annotated[str, Form()] = "",
    season: Annotated[str, Form()] = "",
    intensity: Annotated[str, Form()] = "",
    budget: Annotated[int | None, Form()] = None,
    notes: Annotated[str, Form()] = "",
):
    try:
        answers = FinderInput.model_validate(
            dict(
                category=category or gender,
                family=family,
                occasion=occasion,
                season=season,
                intensity=intensity,
                budget=budget * 100 if budget is not None else None,
            )
        ).model_dump()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Проверьте ответы на вопросы") from None
    products = db.scalars(_products_query()).all()
    results = recommend(products, answers)
    return render(
        request,
        "public/finder_results.html",
        results=results,
        products=[result.product for result in results],
        answers=answers,
        notes=notes,
    )


@router.get("/pages")
def pages_index(request: Request, db: Db):
    return render(request, "public/pages.html", pages=published_pages(db), page=None)


@router.get("/pages/{slug}")
def page_detail(request: Request, db: Db, slug: str):
    page = next((p for p in published_pages(db) if p.slug == slug), None)
    if page is None:
        raise HTTPException(404, "Страница не найдена")
    return render(request, "public/pages.html", page=page, body=render_content(page.content))


@router.get("/collections")
def collections_index(request: Request, db: Db):
    return render(
        request, "public/collection.html", collections=published_collections(db), collection=None
    )


@router.get("/collections/{slug}")
def collection_detail(request: Request, db: Db, slug: str):
    collection = next((c for c in published_collections(db) if c.slug == slug), None)
    if collection is None:
        raise HTTPException(404, "Коллекция не найдена")
    return render(
        request,
        "public/collection.html",
        collection=collection,
        products=collection_products(collection),
    )
