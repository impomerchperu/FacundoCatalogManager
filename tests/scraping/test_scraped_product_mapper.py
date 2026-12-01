import hashlib
from pathlib import Path

from bs4 import BeautifulSoup

import services.scraping.catalog_sync_service as catalog_sync_module
from models.product import Product
from models.scraping.scraped_product import ScrapedProduct
from scrapers.extractors.product_extractor import ProductExtractor
from services.scraping.catalog_sync_service import CatalogSyncService
from services.scraping.product_diff_service import ProductDiffService
from services.scraping.product_hash_service import ProductHashService
from services.scraping.scraped_product_mapper import ScrapedProductMapper
from tests.scraping.catalog_sync_test_doubles import InMemoryCatalogRepository
from tests.scraping.image_test_utils import image_bytes


def test_product_extractor_populates_all_catalog_prices():
    html = """
    <article>
        <h2 class="brxe-heading">Producto de prueba</h2>
        <p class="brxe-heading">FB-9012</p>
        <div class="content-precio">
            <h3>Precio Muestra</h3>
            <h4>S/ 8.50</h4>
        </div>
        <div class="content-precio">
            <h3>Precio Ciento</h3>
            <h4>S/ 770.00</h4>
        </div>
        <div class="content-precio">
            <h3>Precio Millar</h3>
            <h4>S/ 7500.00</h4>
        </div>
    </article>
    """

    product = ProductExtractor().extract(
        BeautifulSoup(html, "lxml"),
        url="https://example.com/producto/fb-9012/",
        category="Jarros Mug",
    )

    assert product.code == "FB-9012"
    assert product.price_sample == 8.5
    assert product.price_hundred == 770.0
    assert product.price_thousand == 7500.0
    assert product.price == 8.5


def test_scraped_product_mapper_preserves_all_catalog_prices():
    html = """
    <article>
        <h2 class="brxe-heading">Producto de prueba</h2>
        <p class="brxe-heading">FB-9013</p>
        <div class="content-precio">
            <h3>Precio Muestra</h3>
            <h4>S/ 9.25</h4>
        </div>
        <div class="content-precio">
            <h3>Precio Ciento</h3>
            <h4>S/ 820.00</h4>
        </div>
        <div class="content-precio">
            <h3>Precio Millar</h3>
            <h4>S/ 7900.00</h4>
        </div>
    </article>
    """

    scraped = ProductExtractor().extract(
        BeautifulSoup(html, "lxml"),
        url="https://example.com/producto/fb-9013/",
        category="Jarros Mug",
    )
    product = ScrapedProductMapper().to_product(scraped)

    assert product.code == "FB-9013"
    assert product.price == 9.25
    assert product.price_sample == 9.25
    assert product.price_hundred == 820.0
    assert product.price_thousand == 7900.0
    assert product.content_hash


def test_scraped_product_mapper_recomputes_catalog_hash():
    scraped = ScrapedProduct(
        code="FB-9014",
        name="Producto hash",
        price=25,
        price_sample=25,
        stock=7,
        content_hash="legacy-hash-must-not-be-copied",
    )

    product = ScrapedProductMapper().to_product(scraped)
    expected = ProductHashService().generate(scraped)

    assert product.content_hash == expected
    assert product.content_hash != scraped.content_hash


def test_scraped_product_mapper_preserves_authoritative_detail_html():
    source_html = (
        '<p style="text-align: center"><strong>Marca:</strong> Bright Office</p>'
    )
    scraped = ScrapedProduct(
        code="FB-1504",
        name="Enmicadora Metálica A4",
        description="Marca: Bright Office",
        description_html=source_html,
        description_is_authoritative=True,
    )

    product = ScrapedProductMapper().to_product(scraped)

    assert product.description == scraped.description
    assert product.description_html == source_html
    assert product.description_is_authoritative
    assert product.content_hash == ProductHashService().generate(scraped)


def test_verified_placeholder_survives_mapping_without_removing_accepted_image(
    tmp_path, monkeypatch,
):
    import scrapers.images.product_image_storage as storage_module

    monkeypatch.setattr(
        catalog_sync_module,
        "resolve_data_path",
        lambda value: Path(value) if Path(value).is_absolute() else tmp_path / value,
    )
    monkeypatch.setattr(
        catalog_sync_module, "IMAGE_PRODUCTS_DIR", tmp_path / "data/images/products",
    )
    monkeypatch.setattr(
        storage_module,
        "to_data_relative_path",
        lambda value: str(Path(value).resolve().relative_to(tmp_path)).replace("\\", "/"),
    )
    old_url = "https://site.test/Nuevo-Producto.png"
    placeholder_url = "https://site.test/woocommerce-placeholder.png"
    repository = InMemoryCatalogRepository()
    existing = Product(code="FB-3017", name="Producto", price=10)
    existing.image_url = old_url
    existing.image_path = "data/images/products/FB-3017/FB-3017-01.png"
    saved = tmp_path / existing.image_path
    saved.parent.mkdir(parents=True)
    payload = image_bytes("PNG", (30, 40, 50))
    saved.write_bytes(payload)
    existing.image_hash = hashlib.sha256(payload).hexdigest()
    existing.gallery_images = [{
        "url": old_url,
        "image_path": existing.image_path,
        "image_hash": existing.image_hash,
        "position": 1,
    }]
    repository.save(existing)

    scraped = ScrapedProduct(
        code="FB-3017",
        name="Producto",
        price=10,
        source_gallery_urls=[placeholder_url],
        source_gallery_verified=True,
    )
    mapped = ScrapedProductMapper().to_product(scraped)
    assert mapped.source_gallery_urls == [placeholder_url]
    assert mapped.source_gallery_verified

    result = CatalogSyncService(
        repository, ProductDiffService(),
    ).sync([mapped], prune_missing=False)

    stored = repository.get("FB-3017")
    assert result.processed == 1
    assert stored is not None
    assert stored.image_url == old_url
    assert stored.image_path == existing.image_path
    assert stored.image_hash == existing.image_hash
    assert [image["url"] for image in stored.gallery_images] == [old_url]
    assert saved.is_file()
