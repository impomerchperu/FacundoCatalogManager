from config.scraping_config import (
    MAX_RETRIES,
    REQUEST_TIMEOUT,
    SCRAPING_CATEGORY_WORKERS,
    SCRAPING_HTTP_WORKERS,
    SCRAPING_IMAGE_WORKERS,
    SCRAPING_MAX_WORKERS,
    STORE_URL,
)
from services.scraping.scraping_config import ScrapingConfig


def test_scraping_configuration():
    assert REQUEST_TIMEOUT > 0
    assert MAX_RETRIES > 0
    assert SCRAPING_CATEGORY_WORKERS == 12
    assert SCRAPING_HTTP_WORKERS == 28
    assert SCRAPING_HTTP_WORKERS >= SCRAPING_CATEGORY_WORKERS


def test_high_level_config_uses_canonical_transport_defaults():
    config = ScrapingConfig()

    assert config.catalog_url == STORE_URL
    assert config.request_timeout == REQUEST_TIMEOUT
    assert config.max_retries == MAX_RETRIES
    assert config.category_workers == 12
    assert config.detail_workers == SCRAPING_MAX_WORKERS
    assert config.detail_workers == 24
    assert config.http_workers == 28
    assert config.jsf_http_concurrency == 8
    assert config.image_workers == SCRAPING_IMAGE_WORKERS == 16
    assert config.gallery_workers == 12
    assert not hasattr(config, "source_page_cache_ttl_seconds")
    assert not hasattr(config, "refresh_source_pages")
