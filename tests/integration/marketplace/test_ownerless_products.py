import io
import uuid

import pytest
from fastapi.testclient import TestClient

from app.db.models.marketplace import AlbumDetail, MerchDetail, Product
from main import app

# ───────────────────────────────────────────────────────────────
# bugs.md #41: a product with no album/merch detail has no owning company. It used to be
# manageable by every company's manager; it now belongs to the platform, so only an admin changes
# it, attaches it to an idol or group, or creates such products in bulk
# (plans/rbac-redesign.md, 0.4). Orders and the manager pages are covered in
# test_order_fulfillment.py and test_product_management.py.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


@pytest.fixture
def world(seed):
    company = seed.company()
    return {
        "seed": seed,
        "ownerless": seed.product(seed.category().id, price=1000.0),
        "idol": seed.idol(company.id),
        "manager": seed.user("manager", company_id=company.id),
        "admin": seed.user("admin"),
    }


def as_(world, who):
    return world["seed"].headers(world[who])


def update_payload(product, **changes):
    return {"name": product.name, "price": product.price, "description": "d", "quantity": 5,
            "category_id": str(product.category_id), **changes}


def test_a_manager_cannot_change_an_ownerless_product(world):
    product, headers = world["ownerless"], as_(world, "manager")

    assert client.put(f"/products/update/{product.id}", json=update_payload(product, name="mine"), headers=headers).status_code == 403
    image = {"image": ("x.png", io.BytesIO(b"\x89PNG fake"), "image/png")}
    assert client.post(f"/products/{product.id}/image", files=image, headers=headers).status_code == 403
    assert client.patch(f"/products/activate/{product.id}", headers=headers).status_code == 403
    assert client.get(f"/products/{product.id}/sales", headers=headers).status_code == 403


def test_an_admin_still_changes_an_ownerless_product(world):
    product = world["ownerless"]

    res = client.put(f"/products/update/{product.id}", json=update_payload(product, name="renamed"), headers=as_(world, "admin"))

    assert res.status_code == 200


@pytest.mark.parametrize("kind", ["album", "merch"])
def test_a_manager_cannot_claim_an_ownerless_product_by_attaching_their_idol(world, kind):
    product = world["ownerless"]
    body = {"product_id": str(product.id), "idol_id": str(world["idol"].id)}

    res = client.post(f"/{kind}_details/add", json=body, headers=as_(world, "manager"))

    assert res.status_code == 403
    seed = world["seed"]
    seed.db.expire_all()
    assert seed.db.get(AlbumDetail if kind == "album" else MerchDetail, product.id) is None


def test_an_admin_can_attach_an_ownerless_product_to_an_idol(world):
    product = world["ownerless"]
    body = {"product_id": str(product.id), "idol_id": str(world["idol"].id)}

    assert client.post("/album_details/add", json=body, headers=as_(world, "admin")).status_code == 200
    world["seed"].track(AlbumDetail, product.id)
    # Now owned by the idol's company, so that company's manager can manage it.
    assert client.put(f"/products/update/{product.id}", json=update_payload(product, name="owned"),
                      headers=as_(world, "manager")).status_code == 200


def test_attaching_a_product_shows_on_the_manager_page_at_once(world):
    # The manager page is cached; attaching the product to the manager's idol changes its owner,
    # so the cache must go with it.
    product, manager = world["ownerless"], as_(world, "manager")
    page = client.get("/products/manager-products-page", headers=manager)
    assert str(product.id) not in {p["id"] for p in page.json()["products"]}

    body = {"product_id": str(product.id), "idol_id": str(world["idol"].id)}
    assert client.post("/album_details/add", json=body, headers=as_(world, "admin")).status_code == 200
    world["seed"].track(AlbumDetail, product.id)

    page = client.get("/products/manager-products-page", headers=manager)
    assert str(product.id) in {p["id"] for p in page.json()["products"]}

    assert client.delete(f"/album_details/delete/{product.id}", headers=as_(world, "admin")).status_code == 200
    page = client.get("/products/manager-products-page", headers=manager)
    assert str(product.id) not in {p["id"] for p in page.json()["products"]}


def test_add_product_is_admin_only(world):
    # Like bulk_products: the product gets no detail, so it would be ownerless (platform-owned)
    # and its manager couldn't manage it afterwards.
    seed = world["seed"]
    name = f"plain-{uuid.uuid4()}"
    form = {"name": name, "price": "500", "description": "d", "quantity": "3", "category_id": str(world["ownerless"].category_id)}

    assert client.post("/products/add_product", data=form, headers=as_(world, "manager")).status_code == 403
    assert client.post("/products/add_product", data=form, headers=as_(world, "admin")).status_code == 200
    for product in seed.db.query(Product).filter(Product.name == name).all():
        seed.track(Product, product.id)


def test_bulk_products_is_admin_only(world):
    seed, category_id = world["seed"], str(world["ownerless"].category_id)
    name = f"bulk-{uuid.uuid4()}"
    body = [{"name": name, "price": 500, "description": "d", "quantity": 3, "category_id": category_id}]

    assert client.post("/products/bulk_products", json=body, headers=as_(world, "manager")).status_code == 403
    assert client.post("/products/bulk_products", json=body, headers=as_(world, "admin")).status_code == 200
    for product in seed.db.query(Product).filter(Product.name == name).all():
        seed.track(Product, product.id)
