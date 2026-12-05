from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock
from time import sleep
from types import SimpleNamespace

from scrapers.collectors.product_collection_scraper import ProductCollectionScraper


def test_detail_cache_coalesces_concurrent_fetches():
    collection = ProductCollectionScraper(
        category_scraper=object(),
        card_extractor=object(),
        product_extractor=object(),
        detail_extractor=object(),
        max_workers=2,
    )
    payload = SimpleNamespace(code="FB-1600", name="Producto")
    fetch_started = Event()
    release_fetch = Event()
    calls = []

    def fetch(detail_url, category_name):
        calls.append((detail_url, category_name))
        fetch_started.set()
        assert release_fetch.wait(timeout=2)
        return payload

    collection._fetch_detail_product = fetch

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                collection._get_detailed_product,
                "code:fb-1600",
                "https://example.com/producto/fb-1600/",
                "Categoria A",
            )
            assert fetch_started.wait(timeout=2)
            second_future = executor.submit(
                collection._get_detailed_product,
                "code:fb-1600",
                "https://example.com/producto/fb-1600/",
                "Categoria B",
            )
            release_fetch.set()

            assert first_future.result(timeout=2) is payload
            assert second_future.result(timeout=2) is payload

        metrics = collection.get_detail_metrics()
        assert calls == [
            (
                "https://example.com/producto/fb-1600/",
                "Categoria A",
            )
        ]
        assert metrics["detail_requests"] == 1
        assert metrics["detail_cache_size"] == 1
    finally:
        collection.close()


def test_detail_fetches_overlap_while_html_extraction_is_serial():
    fetch_barrier = Barrier(2)
    extraction_lock = Lock()
    active_extractions = 0
    peak_extractions = 0

    class Source:
        @staticmethod
        def get_html(url):
            fetch_barrier.wait(timeout=2)
            return url

        @staticmethod
        def _parse(html):
            return html

    class Extractor:
        @staticmethod
        def extract(soup, *, url, category):
            nonlocal active_extractions, peak_extractions
            with extraction_lock:
                active_extractions += 1
                peak_extractions = max(peak_extractions, active_extractions)
            sleep(0.02)
            with extraction_lock:
                active_extractions -= 1
            return SimpleNamespace(code=soup, url=url, category=category)

    collection = ProductCollectionScraper(
        category_scraper=Source(),
        card_extractor=object(),
        product_extractor=object(),
        detail_extractor=Extractor(),
        max_workers=2,
    )
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(collection._fetch_detail_product, code, "Categoría")
                for code in ("FB-1", "FB-2")
            ]
            products = [future.result(timeout=2) for future in futures]

        assert [product.code for product in products] == ["FB-1", "FB-2"]
        assert all(product.category == "Categoría" for product in products)
        assert peak_extractions == 1
    finally:
        collection.close()
