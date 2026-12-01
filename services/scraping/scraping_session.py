import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from models.scraping.scraping_history import ScrapingHistory
from scrapers.images.image_validation import (
    begin_image_verification_cache,
    clear_image_verification_cache,
)

LOGGER = logging.getLogger(__name__)


@dataclass
class ScrapingSessionResult:
    """Resultado de una ejecución completa de scraping."""

    started_at: datetime | None = None
    finished_at: datetime | None = None
    processed: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    generated: int = 0
    missing_code: int = 0
    categories_processed: int = 0
    products_expected: int = 0
    expected_category_occurrences: int = 0
    products_found: int = 0
    products_unique: int = 0
    products_multiple_categories: int = 0
    duplicate_occurrences: int = 0
    category_occurrence_gap: int = 0
    coverage_complete: bool = True
    category_summary: list[dict] = field(default_factory=list)
    multiple_category_products: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    products: list = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)
    history_id: int | None = None

    @property
    def classified_total(self) -> int:
        return self.created + self.updated + self.unchanged

    @property
    def counts_are_consistent(self) -> bool:
        return self.classified_total == self.products_unique

    def success(self) -> bool:
        return self.coverage_complete and not self.errors

    def status(self) -> str:
        return "SUCCESS" if self.success() else "ERROR"


class ScrapingSession:
    """Coordina scraping, aplicación automática y registro de cambios."""

    def __init__(self, runner, history_repository=None, catalog_repository=None):
        self.runner = runner
        self.history_repository = history_repository
        self.catalog_repository = catalog_repository
        self.result = ScrapingSessionResult()
        self._image_review_batch: str | None = None

    def execute(self, categories=None, progress_callback=None):
        return self._execute(lambda: self.runner.run(categories or [], progress_callback))

    def execute_all(self, progress_callback=None):
        return self._execute(lambda: self.runner.run_all(progress_callback))

    def close(self) -> None:
        """Cierra el pipeline cuando finaliza la vida de la sesión."""
        close_runner = getattr(self.runner, "close", None)
        if callable(close_runner):
            close_runner()
            return

        # Compatibilidad con runners antiguos sin API explícita de cierre.
        sync_service = getattr(self.runner, "scraping_service", None)
        scraper_service = getattr(sync_service, "scraper_service", None)
        close_scraper = getattr(scraper_service, "close", None)
        if callable(close_scraper):
            close_scraper()

    def _execute(self, operation):
        self.result = ScrapingSessionResult(started_at=datetime.now(timezone.utc))
        db = getattr(self.history_repository, "db", None)
        transaction_started = False
        try:
            begin_image_verification_cache()
            self._begin_image_review_batch()
            if db is not None:
                db.begin()
                transaction_started = True
            products = operation()
            self.result.products = products or []
            self._extract_sync_result()
            self._validate_source_page_refresh()
            if not self.result.counts_are_consistent:
                self.result.errors.append(
                    "Inconsistencia en el resumen de sincronización: "
                    f"procesados={self.result.processed}, "
                    f"clasificados={self.result.classified_total}, "
                    f"únicos={self.result.products_unique}."
                )
            if self.result.errors:
                self._rollback_transaction(db, transaction_started)
                transaction_started = False
                self._discard_image_review_batch()
                self.result.finished_at = datetime.now(timezone.utc)
                self._write_error_result_artifact()
                self._save_history_in_clean_transaction(db)
                return self.result

            self._persist_catalog_products()

            self.result.finished_at = datetime.now(timezone.utc)
            self._save_history()
            if db is not None and transaction_started:
                db.commit()
                transaction_started = False

            self._finalize_catalog_post_commit()

            batch_id = self._image_review_batch
            self._finalize_image_review_batch()
            self._apply_deferred_image_review(batch_id)
        except Exception as error:  # noqa: BLE001
            self._rollback_transaction(db, transaction_started)
            transaction_started = False
            self._discard_image_review_batch()
            self.result.errors.append(str(error))
            self.result.finished_at = datetime.now(timezone.utc)
            self._write_error_result_artifact()
            try:
                self._save_history_in_clean_transaction(db)
            except Exception as history_error:  # noqa: BLE001
                self.result.errors.append(
                    f"No se pudo registrar el historial del error: {history_error}"
                )
        finally:
            try:
                self._flush_source_page_cache()
            finally:
                clear_image_verification_cache()
        return self.result

    def _validate_source_page_refresh(self) -> None:
        """Do not commit a run that could not verify every requested detail page."""
        sync_service = getattr(self.runner, "scraping_service", None)
        browser_getter = getattr(sync_service, "_browser", None)
        browser = browser_getter() if callable(browser_getter) else None
        metrics_getter = getattr(browser, "get_source_page_cache_metrics", None)
        if not callable(metrics_getter):
            return
        metrics = metrics_getter() or {}
        if not isinstance(metrics, dict):
            return
        request_errors = int(metrics.get("request_errors", 0) or 0)
        empty_responses = int(metrics.get("empty_response_fallbacks", 0) or 0)
        stale_fallbacks = int(metrics.get("stale_fallbacks", 0) or 0)
        if request_errors or empty_responses or stale_fallbacks:
            self.result.coverage_complete = False
            self.result.errors.append(
                "Actualización de fichas incompleta: no se aplicaron cambios "
                "porque hubo consultas fallidas, respuestas vacías o datos "
                "de caché sin verificar ("
                f"errores={request_errors}, vacías={empty_responses}, "
                f"caché_antigua={stale_fallbacks})."
            )

    def _flush_source_page_cache(self) -> None:
        """Flush pending HTML writes only after catalog commit/rollback."""
        sync_service = getattr(self.runner, "scraping_service", None)
        browser = None
        browser_getter = getattr(sync_service, "_browser", None)
        if callable(browser_getter):
            try:
                browser = browser_getter()
            except Exception:
                LOGGER.exception("No se pudo localizar el navegador para vaciar el caché.")

        if browser is None:
            scraper_service = getattr(sync_service, "scraper_service", None)
            scraper = getattr(scraper_service, "scraper", None)
            browser = getattr(scraper, "browser", None)
            if browser is None:
                category_scraper = getattr(scraper, "category_scraper", None)
                browser = getattr(category_scraper, "browser", None)

        flush = getattr(browser, "flush_source_page_cache", None)
        if not callable(flush):
            return
        try:
            flush_result = flush()
            pending = flush_result if isinstance(flush_result, int) else 0
        except Exception:
            # The cache is an optimization; a cache write failure must not
            # undo a catalog commit or mask the original scraping result.
            LOGGER.exception("No se pudo persistir el caché de páginas de producto.")
            return
        if pending:
            LOGGER.info("Páginas de producto persistidas en caché: %d", pending)

    def _finalize_catalog_post_commit(self) -> None:
        """Finaliza tareas de catálogo que requieren la transacción ya confirmada."""
        sync_service = getattr(self.runner, "scraping_service", None)
        catalog_sync = getattr(sync_service, "catalog_sync_service", None)
        finalize = getattr(catalog_sync, "finalize_post_commit", None)
        if callable(finalize):
            finalize()

    def _apply_deferred_image_review(self, batch_id: str | None) -> None:
        service = self._image_review_service()
        apply_approved = getattr(service, "apply_approved", None)
        if not callable(apply_approved):
            return
        try:
            apply_approved(batch_id)
        except (OSError, ValueError, RuntimeError):
            # Una decisión de imagen no debe convertir una ejecución de
            # catálogo exitosa en una ejecución fallida. La revisión queda
            # pendiente para el siguiente ciclo.
            return

    def _image_review_service(self):
        sync_service = getattr(self.runner, "scraping_service", None)
        adapter = getattr(sync_service, "image_sync_adapter", None)
        image_sync = getattr(adapter, "image_sync", None)
        return getattr(image_sync, "review_service", None)

    def _begin_image_review_batch(self) -> None:
        service = self._image_review_service()
        begin = getattr(service, "begin_batch", None)
        if callable(begin):
            value = begin()
            self._image_review_batch = str(value) if value else None

    def _finalize_image_review_batch(self) -> None:
        service = self._image_review_service()
        finalize = getattr(service, "finalize_batch", None)
        if callable(finalize):
            finalize(self._image_review_batch)
        self._image_review_batch = None

    def _discard_image_review_batch(self) -> None:
        service = self._image_review_service()
        discard = getattr(service, "discard_batch", None)
        if callable(discard):
            discard(self._image_review_batch)
        self._image_review_batch = None

    def _only_coverage_error(self):
        coverage_errors = [
            error
            for error in self.result.errors
            if str(error).startswith("Cobertura del catálogo incompleta:")
        ]
        return bool(coverage_errors) and len(coverage_errors) == len(self.result.errors)

    def _persist_pending_full_run_failure(self):
        sync_service = getattr(self.runner, "scraping_service", None)
        persist_pending = getattr(sync_service, "persist_pending_full_run_failure", None)
        if not callable(persist_pending):
            return
        persist_pending()

    @staticmethod
    def _rollback_transaction(db, transaction_started):
        if db is not None and transaction_started:
            db.rollback()

    def _save_history_in_clean_transaction(self, db):
        if db is None:
            self._save_history()
            return
        try:
            db.begin()
            self._persist_pending_full_run_failure()
            self._save_history()
            db.commit()
        except Exception:
            db.rollback()
            raise

    def _write_error_result_artifact(self):
        sync_service = getattr(self.runner, "scraping_service", None)
        catalog_sync = getattr(sync_service, "catalog_sync_service", None)
        writer = getattr(catalog_sync, "result_writer", None)
        result = getattr(catalog_sync, "last_sync_result", None)
        if writer is None or result is None:
            return
        result.errors = list(dict.fromkeys([*result.errors, *self.result.errors]))
        result.finished_at = self.result.finished_at
        result.success = False
        codes = {
            str(getattr(product, "code", "")).strip().upper().casefold()
            for product in self.result.products
            if str(getattr(product, "code", "")).strip()
        }
        writer.write(result, codes)

    def _persist_catalog_products(self):
        if self.catalog_repository is None:
            return
        sync_service = getattr(self.runner, "scraping_service", None)
        catalog_sync_service = getattr(sync_service, "catalog_sync_service", None)
        if catalog_sync_service is not None:
            return
        for product in self.result.products:
            self.catalog_repository.save(product)

    def _get_scraping_run_id(self) -> int | None:
        """Obtiene la ejecución normalizada asociada a la sesión actual."""
        sync_service = getattr(self.runner, "scraping_service", None)
        repository = getattr(sync_service, "normalized_repository", None)
        run_id = getattr(repository, "last_run_id", None)
        if run_id is None:
            return None
        try:
            value = int(run_id)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    def _extract_sync_result(self):
        sync_service = self.runner.scraping_service
        sync_result = getattr(sync_service, "last_sync_result", None)
        catalog_sync = getattr(sync_service, "catalog_sync_service", None)
        catalog_result = getattr(catalog_sync, "last_sync_result", None)
        if sync_result is None:
            self.result.processed = len(self.result.products)
            self.result.products_expected = 0
            self.result.products_found = self.result.processed
            self.result.products_unique = self.result.processed
            return
        self.result.processed = sync_result.processed
        self.result.created = sync_result.created
        self.result.updated = sync_result.updated
        self.result.unchanged = sync_result.unchanged
        self.result.deleted = sync_result.deleted
        self.result.generated = sync_result.generated
        self.result.missing_code = getattr(sync_result, "missing_code", 0)
        self.result.changes = list(sync_result.changes)
        self.result.errors.extend(sync_result.errors)
        coverage_result = sync_result
        if (
            getattr(coverage_result, "expected_category_occurrences", 0) <= 0
            and catalog_result is not None
        ):
            coverage_result = catalog_result
        self.result.categories_processed = getattr(
            coverage_result,
            "categories_processed",
            getattr(sync_result, "categories_processed", 0),
        )
        self.result.products_expected = getattr(coverage_result, "products_expected", 0)
        self.result.expected_category_occurrences = getattr(
            coverage_result,
            "expected_category_occurrences",
            0,
        )
        self.result.products_found = getattr(
            coverage_result,
            "products_found",
            len(self.result.products),
        )
        self.result.products_unique = getattr(
            coverage_result,
            "products_unique",
            len(self.result.products),
        )
        self.result.products_multiple_categories = getattr(
            coverage_result,
            "products_multiple_categories",
            0,
        )
        self.result.duplicate_occurrences = getattr(
            coverage_result,
            "duplicate_occurrences",
            0,
        )
        self.result.category_occurrence_gap = getattr(
            coverage_result,
            "category_occurrence_gap",
            max(
                self.result.expected_category_occurrences - self.result.products_found,
                0,
            ),
        )
        self.result.coverage_complete = bool(
            getattr(coverage_result, "coverage_complete", True),
        )
        self.result.category_summary = list(
            getattr(coverage_result, "category_summary", []),
        )
        self.result.multiple_category_products = list(
            getattr(coverage_result, "multiple_category_products", []),
        )
        if not self.result.coverage_complete:
            self.result.errors.append(
                "Cobertura del catálogo incompleta: "
                f"esperados={self.result.expected_category_occurrences}, "
                f"encontrados={self.result.products_found}, "
                f"brecha={self.result.category_occurrence_gap}."
            )

    def _save_history(self):
        if self.history_repository is None:
            return
        if self.result.started_at is None or self.result.finished_at is None:
            return
        message = (
            "Descarga completada y cambios aplicados automáticamente."
            if self.result.success()
            else (
                "Descarga finalizada con cobertura incompleta; "
                "cambios del catálogo no aplicados."
                if self._only_coverage_error()
                else "Descarga finalizada con errores; cambios del catálogo no aplicados."
            )
        )
        history = ScrapingHistory(
            started_at=self.result.started_at,
            finished_at=self.result.finished_at,
            processed=self.result.processed,
            created=self.result.created,
            updated=self.result.updated,
            unchanged=self.result.unchanged,
            deleted=self.result.deleted,
            generated=self.result.generated,
            categories_processed=self.result.categories_processed,
            products_expected=self.result.products_expected,
            products_found=self.result.products_found,
            products_unique=self.result.products_unique,
            products_multiple_categories=self.result.products_multiple_categories,
            duplicate_occurrences=self.result.duplicate_occurrences,
            category_summary=self.result.category_summary,
            multiple_category_products=self.result.multiple_category_products,
            errors=len(self.result.errors),
            status=self.result.status(),
            message=message,
        )
        self.result.history_id = self.history_repository.save(
            history,
            self.result.changes,
            self.result.products,
        )
        scraping_run_id = self._get_scraping_run_id()
        if scraping_run_id is not None:
            self.history_repository.link_scraping_run(
                scraping_run_id,
                self.result.history_id,
            )
