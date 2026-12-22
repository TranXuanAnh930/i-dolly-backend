import uuid
from datetime import date
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.authz import CompanyScope, Permission, ScopeKind, scope_for
from app.authz.deps import require
from app.cache.cache_service import CacheService
from app.cache.rate_limit import ip_key, rate_limit, user_key
from app.db.models.identity import Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.exception.handlers import request_validation_error
from app.schema.common import MessageResponse
from app.schema.marketplace import (
    ManagerProductFormPageRead,
    ManagerProductsPageRead,
    ProductCreate,
    ProductDetailRead,
    ProductRead,
    ProductSalesPageRead,
    ProductsPageRead,
    ProductWithCategoryRead,
    ProductWithDetailCreate,
    StorePageRead,
)
from app.services.marketplace.product_service import ProductService
from app.utils.storage import StorageError, get_storage

router = APIRouter(prefix="/products", tags=["Products"])

# Not used by the frontend.
@router.get("/all", response_model=List[ProductRead])
def list_of_existing_products(_:None=Depends(rate_limit(30,60,ip_key)), db:Session=Depends(get_db)) -> List[ProductRead]:
    db_products = CacheService.get_cached_products(db)
    return db_products

@router.get("/store-page", response_model=StorePageRead)
def get_store_page_data(_:None=Depends(rate_limit(30,60,ip_key)),db: Session = Depends(get_db)) -> StorePageRead:
    result = CacheService.get_cached_store_page(db)
    return result

@router.get("/{id}/detail", response_model=ProductDetailRead)
def get_product_detail_by_id(id: uuid.UUID, _: None = Depends(rate_limit(30, 60, ip_key)), db: Session = Depends(get_db)) -> ProductDetailRead:
    result = CacheService.get_cached_product_detail(db, id)
    if not result:
        raise HTTPException(status_code=404, detail="Product not found")
    return result

# Staff always get their own company's products; only admins may choose company_id (omitting it
# returns every product), and only they get the platform's ownerless products.
def _page_scope(current_user: Users, company_id: uuid.UUID | None) -> CompanyScope:
    scope = scope_for(current_user, Permission.console_read, company_id)
    if scope.kind == ScopeKind.none:  # the route gate refuses these first; never read as "all"
        raise HTTPException(status_code=403, detail="Manager or admin access required")
    return scope

@router.get("/manager-products-page", response_model=ManagerProductsPageRead)
def get_manager_products_page_data(company_id: uuid.UUID | None = None, current_user: Users = Depends(require(Permission.console_read)), _: None = Depends(rate_limit(30, 60, user_key)), db: Session = Depends(get_db)) -> ManagerProductsPageRead:
    scope = _page_scope(current_user, company_id)
    return CacheService.get_cached_manager_products_page(db, scope.company_id, include_ownerless=scope.include_ownerless)

@router.get("/manager-product-form-page", response_model=ManagerProductFormPageRead)
def get_manager_product_form_page_data(company_id: uuid.UUID | None = None, current_user: Users = Depends(require(Permission.console_read)), _: None = Depends(rate_limit(30, 60, user_key)), db: Session = Depends(get_db)) -> ManagerProductFormPageRead:
    scope = _page_scope(current_user, company_id)
    page = CacheService.get_cached_manager_product_form_page(db, scope.company_id, include_ownerless=scope.include_ownerless)
    return ProductService.scope_manager_product_form_page(page, current_user)

@router.get("/{id}/sales", response_model=ProductSalesPageRead)
def get_product_sales(
    id: uuid.UUID,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    current_user: Users = Depends(require(Permission.console_read)),
    db: Session = Depends(get_db),
) -> ProductSalesPageRead:
    try:
        return ProductService.get_product_sales_page(db, id, current_user, page, limit)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e

# Not used by the frontend.
@router.get("/search/{id:uuid}", response_model=ProductWithCategoryRead)
def search_existing_product(id:uuid.UUID, _:None=Depends(rate_limit(10,60,ip_key)), db:Session=Depends(get_db)) -> ProductWithCategoryRead:
    db_product = ProductService.search_product(db, id)
    if not db_product:
        raise HTTPException(status_code=404, detail="Product not found")
    return db_product

# multipart/form-data (product fields plus an optional image file).
# Admin-only: the product gets no album/merch detail, so it belongs to the platform.
@router.post("/add_product", response_model=MessageResponse)
def add_new_product(
    name: str = Form(...),
    price: float = Form(...),
    description: str = Form(...),
    quantity: int = Form(...),
    category_id: uuid.UUID = Form(...),
    image: UploadFile | None = File(None),
    current_user:Users=Depends(require(Permission.platform_catalog)),
    db:Session=Depends(get_db),
) -> MessageResponse:
    image_url = None
    if image is not None:
        try:
            image_url = get_storage().save(image, subfolder="products")
        except StorageError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    product = ProductCreate(
        name=name, price=price, description=description, quantity=quantity,
        category_id=category_id, image_url=image_url,
    )
    try:
        ProductService.add_product(db, product)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    return MessageResponse(msg="Product added successfully")

# Creates a product and its AlbumDetail/MerchDetail row in one request; used by the manager
# "add product" form.
@router.post("/add_with_detail", response_model=MessageResponse)
def add_new_product_with_detail(
    name: str = Form(...),
    price: float = Form(...),
    description: str = Form(...),
    quantity: int = Form(...),
    category_id: uuid.UUID = Form(...),
    detail_kind: str = Form(...),
    idol_id: uuid.UUID | None = Form(None),
    group_id: uuid.UUID | None = Form(None),
    release_date: date | None = Form(None),
    track_count: int | None = Form(None),
    format: str = Form("physical"),
    edition: str | None = Form(None),
    color_id: uuid.UUID | None = Form(None),
    image: UploadFile | None = File(None),
    current_user: Users = Depends(require(Permission.product_manage)),
    db: Session = Depends(get_db),
) -> MessageResponse:
    try:
        data = ProductWithDetailCreate(
            name=name, price=price, description=description, quantity=quantity,
            category_id=category_id, detail_kind=detail_kind, idol_id=idol_id, group_id=group_id,
            release_date=release_date, track_count=track_count, format=format,
            edition=edition, color_id=color_id,
        )
    except ValidationError as e:
        raise request_validation_error(e) from e

    image_url = None
    if image is not None:
        try:
            image_url = get_storage().save(image, subfolder="products")
        except StorageError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        ProductService.add_product_with_detail(db, data, image_url, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    return MessageResponse(msg="Product added successfully")

@router.put("/update/{id}", response_model=MessageResponse)
def update_existing_product(id:uuid.UUID, product:ProductCreate, current_user:Users=Depends(require(Permission.product_manage)), db:Session=Depends(get_db)) -> MessageResponse:
    try:
        ProductService.update_product(db, id, product, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    return MessageResponse(msg="Product Updated successfully")

@router.post("/{id}/image", response_model=MessageResponse)
def upload_product_image(id:uuid.UUID, image: UploadFile = File(...), current_user:Users=Depends(require(Permission.product_manage)), db:Session=Depends(get_db)) -> MessageResponse:
    """Replace a product's image only."""
    try:
        image_url = get_storage().save(image, subfolder="products")
    except StorageError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    try:
        ProductService.set_product_image(db, id, image_url, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    return MessageResponse(msg="Product image updated successfully")

@router.delete("/delete/{id}", response_model=MessageResponse)
def delete_existing_product(id:uuid.UUID, current_user:Users=Depends(require(Permission.product_manage)), db:Session=Depends(get_db)) -> MessageResponse:
    # Soft delete; see product_service.delete_product.
    try:
        ProductService.delete_product(db, id, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    CacheService.delete_cached_group_details()  # group detail pages list the group's products
    return MessageResponse(msg="Product Deleted successfully")

@router.patch("/activate/{id}", response_model=MessageResponse)
def activate_existing_product(id:uuid.UUID, current_user:Users=Depends(require(Permission.product_manage)), db:Session=Depends(get_db)) -> MessageResponse:
    try:
        ProductService.reactivate_product(db, id, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    CacheService.delete_cached_group_details()
    return MessageResponse(msg="Product activated successfully")

# Not used by the frontend.
# Admin-only: the products it creates have no album/merch detail, so they belong to the platform.
@router.post("/bulk_products", response_model=MessageResponse)
def add_new_bulk_products(product:List[ProductCreate], current_user:Users=Depends(require(Permission.platform_catalog)), db:Session=Depends(get_db)) -> MessageResponse:
    try:
        db_product = ProductService.add_bulk_products(db, product)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_products()
    CacheService.delete_cached_manager_products_pages()
    CacheService.delete_cached_product_details()
    return MessageResponse(msg=f"{len(db_product)} bulk products added successfully")

# Not used by the frontend.
@router.get("/pagination", response_model=ProductsPageRead)
def paginated_product(page:int=Query(1, ge=1), limit:int=Query(10, ge=1, le=50), db:Session=Depends(get_db)) -> ProductsPageRead:
    db_product, total = ProductService.pagination_process(db, page, limit)
    return ProductsPageRead(
        page=page,
        limit=limit,
        count=total,
        data=db_product,
    )

# Not used by the frontend.
@router.get("/filter", response_model=ProductsPageRead)
def filter_product(
    category:str,
    name:str | None = None,
    min_price:int | None = None,
    max_price:int | None = None,
    limit:int=Query(10, ge=1, le=50),
    page:int=Query(1, ge=1),
    db:Session=Depends(get_db)
    ) -> ProductsPageRead:
    products, total = ProductService.filter_products(db, category, name, min_price, max_price, limit, page)
    return ProductsPageRead(
        page=page,
        limit=limit,
        count=total,
        data=products,
    )
