from pathlib import Path

import pytest

from models.scraping.category import Category
from services.scraping import scraping_runner
from services.scraping.scraping_config import ScrapingConfig
from services.scraping.scraping_runner import ScrapingRunner


def test_scraping_runner_executes_categories():
    class FakeScrapingService:
        def scrape_category(self, category):
            return [category]

    progress = []

    def callback(current, total):
        progress.append((current, total))

    runner = ScrapingRunner(FakeScrapingService())

    result = runner.run(["cat1", "cat2"], progress_callback=callback)

    assert result == ["cat1", "cat2"]
    assert progress == [(1, 2), (2, 2)]


def test_scraping_runner_marks_directed_mode():
    class FakeScrapingService:
        def sync_categories(self, categories, progress_callback=None):
            return []

    service = FakeScrapingService()
    runner = ScrapingRunner(service)

    runner.run(["cat1"])

    assert service._scraping_mode == "directed"


def test_scraping_runner_wraps_category_sync_with_palette_capture_hooks():
    events = []

    class FakeScrapingService:
        def begin_scraping_run(self):
            events.append("begin")

        def sync_categories(self, categories, progress_callback=None):
            events.append("scrape")
            return []

        def finish_scraping_run(self):
            events.append("finish")
            return 2

    ScrapingRunner(FakeScrapingService()).run(["cat1"])

    assert events == ["begin", "scrape", "finish"]


def test_scraping_runner_marks_full_mode_for_run_all():
    class FakeScrapingService:
        def sync_categories(self, categories, progress_callback=None):
            return []

    class FakeCategoryService:
        def scrape_all(self):
            return ["cat1", "cat2"]

    service = FakeScrapingService()
    runner = ScrapingRunner(service, category_service=FakeCategoryService())

    runner.run_all()

    assert service._scraping_mode == "full"


def test_scraping_runner_does_not_sync_when_public_category_listing_is_missing(
    tmp_path, monkeypatch,
):
    timing_log = tmp_path / "scraping_timing.log"
    monkeypatch.setattr(scraping_runner, "TIMING_LOG", timing_log)

    class FakeScrapingService:
        def sync_categories(self, categories, progress_callback=None):
            raise AssertionError("The catalog must not be modified")

    class FakeCategoryService:
        def scrape_all(self):
            return []

    runner = ScrapingRunner(
        FakeScrapingService(), category_service=FakeCategoryService(),
    )

    with pytest.raises(RuntimeError, match="listado público de categorías"):
        runner.run_all()

    assert "public_category_listing_missing" in timing_log.read_text(
        encoding="utf-8",
    )


def test_scraping_runner_filters_enabled_categories_for_run_all_without_full_prune():
    captured = {}

    class FakeScrapingService:
        def sync_categories(self, categories, progress_callback=None):
            captured["categories"] = categories
            captured["mode"] = self._scraping_mode
            return []

    class FakeCategoryService:
        def scrape_all(self):
            return [
                Category("Cat A", "https://example.test/a"),
                Category("Cat B", "https://example.test/b"),
            ]

    config = ScrapingConfig(enabled_categories=["Cat B"])
    service = FakeScrapingService()
    runner = ScrapingRunner(
        service,
        config=config,
        category_service=FakeCategoryService(),
    )

    runner.run_all()

    assert captured["categories"] == [
        Category("Cat B", "https://example.test/b"),
    ]
    assert captured["mode"] == "directed"


def test_scraping_runner_scales_sync_categories_progress_to_full_pipeline():
    progress = []

    class FakeScrapingService:
        def sync_categories(self, categories, progress_callback=None):
            assert progress_callback is not None
            progress_callback(1, len(categories))
            progress_callback(2, len(categories))
            progress_callback(3, len(categories) * 2)
            return []

    runner = ScrapingRunner(FakeScrapingService())

    runner.run(
        ["cat1", "cat2"],
        progress_callback=lambda current, total: progress.append((current, total)),
    )

    assert progress == [(1, 6), (2, 6), (4, 6), (6, 6)]


def test_scraping_runner_logs_error_and_total_on_sync_failure(tmp_path, monkeypatch):
    timing_log = tmp_path / "scraping_timing.log"
    monkeypatch.setattr(scraping_runner, "TIMING_LOG", Path(timing_log))

    class FakeScrapingService:
        def sync_categories(self, categories, progress_callback=None):
            raise RuntimeError(f"fallo en {categories[0].url}")

    class Category:
        url = "https://example.test/categoria"

    runner = ScrapingRunner(FakeScrapingService())

    with pytest.raises(RuntimeError, match="fallo en"):
        runner.run([Category()])

    content = timing_log.read_text(encoding="utf-8")
    assert "stage=run_error" in content
    assert "error_type=RuntimeError" in content
    assert "fallo en https://example.test/categoria" in content
    assert "stage=run_traceback" in content
    assert "stage=run_total | categories=1" in content
