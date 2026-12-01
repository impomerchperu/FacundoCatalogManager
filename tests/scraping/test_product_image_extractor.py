from bs4 import BeautifulSoup

from scrapers.extractors.product_image_extractor import ProductImageExtractor


def test_product_image_extractor_prefers_first_valid_gallery_image():
    html = """
    <div class="woocommerce-product-gallery">
        <div class="woocommerce-product-gallery__image">
            <a href="https://site.test/uploads/SFPU-40-main.webp">
                <img
                    class="wp-post-image"
                    data-large_image="https://site.test/uploads/SFPU-40-main.webp"
                    src="https://site.test/uploads/SFPU-40-main-300x300.webp"
                    alt="Gota Antiestrés"
                >
            </a>
        </div>
        <div class="woocommerce-product-gallery__image">
            <a href="https://site.test/uploads/SFPU-40-copia-6.webp">
                <img
                    data-large_image="https://site.test/uploads/SFPU-40-copia-6.webp"
                    src="https://site.test/uploads/SFPU-40-copia-6-300x300.webp"
                    alt="Gota Antiestrés"
                >
            </a>
        </div>
    </div>
    """

    candidates = ProductImageExtractor.extract_candidates(
        BeautifulSoup(html, "html.parser"),
        code="FB-4010",
        name="Gota Antiestrés",
    )

    assert candidates
    assert candidates[0]["gallery"] is True
    assert candidates[0]["generic"] is False
    assert candidates[0]["url"] == "https://site.test/uploads/SFPU-40-main.webp"
    assert ProductImageExtractor.extract(
        BeautifulSoup(html, "html.parser"),
        code="FB-4010",
        name="Gota Antiestrés",
    ) == candidates[0]["url"]


def test_product_image_extractor_detects_generic_assets():
    values = (
        "https://site.test/uploads/Logo-Facundo-2026.webp",
        "https://site.test/uploads/woocommerce-placeholder.png",
        "https://site.test/uploads/ausente.webp",
        "https://site.test/uploads/sin-imagen.jpg",
    )

    for value in values:
        assert ProductImageExtractor.is_generic_asset(value) is True

    assert (
        ProductImageExtractor.is_generic_asset(
            "https://site.test/uploads/SFPU-40-copia-6.webp",
        )
        is False
    )


def test_product_image_extractor_keeps_product_photos_that_mention_a_logo():
    url = "https://site.test/uploads/catalogo/FB-9999-logo-personalizable.webp"
    html = f"""
    <div class="woocommerce-product-gallery">
        <img src="{url}" alt="Botella con logo personalizable">
    </div>
    """

    candidates = ProductImageExtractor.extract_candidates(
        BeautifulSoup(html, "html.parser"),
        code="FB-9999",
    )

    assert candidates[0]["generic"] is False
    assert ProductImageExtractor.is_generic_asset(url) is False
    assert ProductImageExtractor.extract(
        BeautifulSoup(html, "html.parser"),
        code="FB-9999",
    ) == url


def test_product_image_extractor_recognizes_site_logo_by_alt_text():
    html = """
    <div class="woocommerce-product-gallery">
        <img src="https://site.test/uploads/header.webp"
             alt="Logo de Importaciones Facundo">
    </div>
    """

    candidates = ProductImageExtractor.extract_candidates(
        BeautifulSoup(html, "html.parser"),
        code="FB-9999",
    )

    assert candidates[0]["generic"] is True


def test_product_image_extractor_keeps_valid_image_ahead_of_generic_image():
    html = """
    <article>
        <img src="https://site.test/uploads/Logo-Facundo-2026.webp">
        <img src="https://site.test/uploads/SFPU-40-copia-6.webp">
        <img src="https://site.test/uploads/box-product-03.webp">
    </article>
    """

    candidates = ProductImageExtractor.extract_candidates(
        BeautifulSoup(html, "html.parser"),
        code="FB-4010",
        name="Gota Antiestrés",
    )

    assert [item["generic"] for item in candidates[:2]] == [False, True]
    assert candidates[-1]["generic"] is True
    assert candidates[0]["url"] == (
        "https://site.test/uploads/SFPU-40-copia-6.webp"
    )



def test_extractor_distinguishes_gallery_container_from_other_image_links():
    html = """
    <div class="woocommerce-product-gallery">
        <div class="woocommerce-product-gallery__image">
            <a href="https://site.test/uploads/FB-1507-2.webp">
                <img data-large_image="https://site.test/uploads/FB-1507-2.webp">
            </a>
        </div>
        <div class="woocommerce-product-gallery__image">
            <a href="https://site.test/uploads/FB-1507-2-scaled.webp">
                <img data-large_image="https://site.test/uploads/FB-1507-2-scaled.webp">
            </a>
        </div>
    </div>
    <div class="related-products">
        <a href="https://site.test/uploads/OTHER.webp">
            <img src="https://site.test/uploads/OTHER.webp">
        </a>
    </div>
    """

    candidates = ProductImageExtractor.extract_candidates(
        BeautifulSoup(html, "html.parser"),
        code="FB-1507",
        name="Producto FB-1507",
        base_url="https://site.test/producto/fb-1507/",
    )
    by_url = {candidate["url"]: candidate for candidate in candidates}

    assert by_url["https://site.test/uploads/FB-1507-2.webp"]["gallery_container"]
    assert by_url[
        "https://site.test/uploads/FB-1507-2-scaled.webp"
    ]["gallery_container"]
    assert not by_url["https://site.test/uploads/OTHER.webp"]["gallery_container"]
