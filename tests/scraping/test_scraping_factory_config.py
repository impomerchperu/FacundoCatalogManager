import sqlite3

from services.scraping.scraping_config import ScrapingConfig


def test_factory_passes_transport_config_to_browser(monkeypatch):
    import services.scraping.scraping_factory as factory_module

    captured = {}

    class FakeDB:
        pass

    class FakeBrowser:
        def __init__(
            self,
            session=None,
            request_timeout=None,
            max_retries=None,
            http_workers=None,
        ):
            captured["session"] = session
            captured["request_timeout"] = request_timeout
            captured["max_retries"] = max_retries
            captured["http_workers"] = http_workers

    monkeypatch.setattr(factory_module, "DBManager", FakeDB)
    monkeypatch.setattr(factory_module, "Browser", FakeBrowser)

    config = ScrapingConfig(
        request_timeout=27,
        max_retries=5,
        http_workers=19,
        download_images=False,
    )

    runner = factory_module.ScrapingFactory.create_runner(config)

    assert captured == {
        "session": None,
        "request_timeout": 27,
        "max_retries": 5,
        "http_workers": 19,
    }
    assert runner.config is config
    assert callable(runner.scraping_service.catalog_sync_service.image_cleanup)


def test_factory_forces_fresh_product_pages_by_default(monkeypatch, tmp_path):
    import services.scraping.scraping_factory as factory_module

    connection = sqlite3.connect(tmp_path / "catalog.db")
    connection.row_factory = sqlite3.Row
    captured = {}

    class FakeDB:
        def __init__(self):
            self.connection = connection

    class FakeBrowser:
        def __init__(self, **_kwargs):
            pass

        def configure_source_page_cache(self, cache, *, force_revalidate=False):
            captured["cache"] = cache
            captured["force_revalidate"] = force_revalidate

    monkeypatch.setattr(factory_module, "DBManager", FakeDB)
    monkeypatch.setattr(factory_module, "Browser", FakeBrowser)
    try:
        factory_module.ScrapingFactory.create_runner(
            ScrapingConfig(download_images=False)
        )
        assert captured["cache"].defer_writes is True
        assert captured["cache"].ttl_seconds == 0
        assert captured["force_revalidate"] is True
    finally:
        connection.close()


def test_factory_passes_configured_image_folder_to_downloader(monkeypatch):
    import services.scraping.scraping_factory as factory_module

    captured = {}

    class FakeDB:
        pass

    class FakeBrowser:
        def __init__(
            self,
            session=None,
            request_timeout=None,
            max_retries=None,
            http_workers=None,
        ):
            pass

    class FakeImageDownloader:
        def __init__(self, output_dir, request_timeout, max_retries):
            captured["output_dir"] = output_dir
            captured["request_timeout"] = request_timeout
            captured["max_retries"] = max_retries

    class FakeImageManager:
        def __init__(self, downloader):
            captured["downloader"] = downloader

    class FakeImageSync:
        def __init__(self, image_manager, max_workers=None):
            captured["image_manager"] = image_manager
            captured["image_workers"] = max_workers

    class FakeImageSyncAdapter:
        def __init__(self, image_sync=None, **kwargs):
            captured["image_sync"] = image_sync
            captured["adapter"] = self

    monkeypatch.setattr(factory_module, "DBManager", FakeDB)
    monkeypatch.setattr(factory_module, "Browser", FakeBrowser)
    monkeypatch.setattr(factory_module, "ImageDownloader", FakeImageDownloader)
    monkeypatch.setattr(factory_module, "SafeImageManager", FakeImageManager)
    monkeypatch.setattr(factory_module, "ImageSync", FakeImageSync)
    monkeypatch.setattr(factory_module, "ImageSyncAdapter", FakeImageSyncAdapter)

    config = ScrapingConfig(
        images_folder="data/custom-images",
        request_timeout=7,
        max_retries=4,
        gallery_workers=9,
    )

    factory_module.ScrapingFactory.create_runner(config)

    assert captured["output_dir"].as_posix() == "data/custom-images/products"
    assert captured["request_timeout"] == 7
    assert captured["max_retries"] == 4
    assert captured["adapter"].gallery_sync.max_workers == 9
