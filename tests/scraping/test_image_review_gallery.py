from pathlib import Path

import scrapers.images.product_image_storage as storage_module
from models.product import Product
from services.scraping import image_review_service as module
from services.scraping.image_review_service import ImageReviewService
from tests.scraping.image_test_utils import image_bytes


class FakeRepository:
    def __init__(self, product):
        self.product = product

    def get_by_code(self, code):
        if self.product is None:
            return None
        return self.product if self.product.code == code else None

    def update(self, product):
        self.product = product
        return product


def _patch_paths(monkeypatch, tmp_path):
    queue_path = tmp_path / "queue.json"
    staging_dir = tmp_path / "image_review_staging"
    products_dir = tmp_path / "data" / "images" / "products"
    gallery_dir = tmp_path / "data" / "images" / "gallery"
    monkeypatch.setattr(module, "QUEUE_PATH", queue_path)
    monkeypatch.setattr(module, "STAGING_DIR", staging_dir)
    monkeypatch.setattr(module, "IMAGE_PRODUCTS_DIR", products_dir)
    monkeypatch.setattr(module, "IMAGE_GALLERY_DIR", gallery_dir)
    monkeypatch.setattr(
        module,
        "resolve_data_path",
        lambda value: value if Path(value).is_absolute() else tmp_path / value,
    )
    monkeypatch.setattr(
        storage_module,
        "to_data_relative_path",
        lambda value: str(Path(value).resolve().relative_to(tmp_path)).replace(
            "\\",
            "/",
        ),
    )
    monkeypatch.setattr(
        module,
        "to_data_relative_path",
        lambda value: str(Path(value).resolve().relative_to(tmp_path)).replace(
            "\\",
            "/",
        ),
    )
    return staging_dir, products_dir


def test_new_gallery_image_requires_acceptance_before_catalog_changes(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    staged = staging_dir / "new.webp"
    staged.parent.mkdir(parents=True)
    payload = image_bytes("WEBP", (20, 50, 90))
    staged.write_bytes(payload)
    product = Product(code="FB-4010", name="Producto", gallery_images=[])
    service = ImageReviewService(FakeRepository(product))
    option = {
        "url": "https://site.test/uploads/FB-4010-new.webp",
        "path": "image_review_staging/new.webp",
        "hash": hashlib.sha256(payload).hexdigest(),
        "generic": False,
        "gallery": True,
    }
    service.register_candidate(
        code=product.code,
        product_name=product.name,
        current_path="",
        current_hash="",
        current_url="",
        candidate_path=option["path"],
        candidate_hash=option["hash"],
        candidate_url=option["url"],
        candidate_options=[option],
        kind="gallery",
    )

    assert product.gallery_images == []
    review_id = service.pending()[0]["id"]
    service.apply_selection(review_id, "accept_gallery")
    result = service.finalize_selected([review_id])

    assert result[0]["added"] == 1
    assert [image["url"] for image in product.gallery_images] == [option["url"]]
    assert product.image_url == option["url"]
    assert not staged.exists()


def test_gallery_delete_old_primary_applies_all_nonexcluded_new_images(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, products_dir = _patch_paths(monkeypatch, tmp_path)
    code = "FB-2200"
    old_path = products_dir / code / "old.webp"
    old_path.parent.mkdir(parents=True)
    old_path.write_bytes(image_bytes("WEBP", (15, 25, 35)))
    old_url = "https://site.test/placeholder.webp"
    product = Product(
        code=code, name="Producto", image_path=f"data/images/products/{code}/old.webp",
        image_url=old_url,
        gallery_images=[{"url": old_url, "image_path": f"data/images/products/{code}/old.webp"}],
    )
    service = ImageReviewService(FakeRepository(product))
    staging_dir.mkdir(parents=True)
    options = []
    for index, color in enumerate([(50, 60, 70), (80, 90, 100), (110, 120, 130)]):
        path = staging_dir / f"new-{index}.webp"
        payload = image_bytes("WEBP", color)
        path.write_bytes(payload)
        options.append({
            "url": f"https://site.test/{code}-{index}.webp",
            "path": f"image_review_staging/new-{index}.webp",
            "hash": hashlib.sha256(payload).hexdigest(),
            "generic": False, "source_primary": index == 0,
        })
    service.register_candidate(
        code=code, product_name=product.name,
        current_path=product.image_path, current_hash="", current_url=old_url,
        candidate_path=options[0]["path"], candidate_hash=options[0]["hash"],
        candidate_url=options[0]["url"], candidate_options=options, kind="gallery",
    )
    review_id = service.pending()[0]["id"]
    service.apply_selection(review_id, "delete")
    service.exclude_candidate(review_id, options[2]["path"])
    assert product.image_url == old_url

    service.finalize_selected([review_id])

    assert product.image_url == options[0]["url"]
    assert [image["url"] for image in product.gallery_images] == [
        options[0]["url"], options[1]["url"],
    ]
    assert old_url not in [image["url"] for image in product.gallery_images]


def test_gallery_selection_keeps_delete_decision_and_other_new_images(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, products_dir = _patch_paths(monkeypatch, tmp_path)
    code = "FB-2201"
    old_path = products_dir / code / "old.webp"
    old_path.parent.mkdir(parents=True)
    old_path.write_bytes(image_bytes("WEBP", (15, 25, 35)))
    old_url = "https://site.test/placeholder.webp"
    product = Product(
        code=code, name="Producto", image_path=f"data/images/products/{code}/old.webp",
        image_url=old_url,
        gallery_images=[{"url": old_url, "image_path": f"data/images/products/{code}/old.webp"}],
    )
    service = ImageReviewService(FakeRepository(product))
    staging_dir.mkdir(parents=True)
    options = []
    for index, color in enumerate([(50, 60, 70), (80, 90, 100)]):
        path = staging_dir / f"new-{index}.webp"
        payload = image_bytes("WEBP", color)
        path.write_bytes(payload)
        options.append({
            "url": f"https://site.test/{code}-{index}.webp",
            "path": f"image_review_staging/new-{index}.webp",
            "hash": hashlib.sha256(payload).hexdigest(),
            "generic": False, "source_primary": index == 0,
        })
    service.register_candidate(
        code=code, product_name=product.name,
        current_path=product.image_path, current_hash="", current_url=old_url,
        candidate_path=options[0]["path"], candidate_hash=options[0]["hash"],
        candidate_url=options[0]["url"], candidate_options=options, kind="gallery",
    )
    review_id = service.pending()[0]["id"]
    service.apply_selection(review_id, "candidate", options[1]["path"])
    service.apply_selection(review_id, "delete")
    selected = service.pending()[0]
    assert selected["selected_action"] == "candidate"
    assert selected["remove_current"] is True

    service.finalize_selected([review_id])

    assert product.image_url == options[1]["url"]
    assert {image["url"] for image in product.gallery_images} == {
        options[0]["url"], options[1]["url"],
    }
    assert old_url not in [image["url"] for image in product.gallery_images]


def test_legacy_gallery_delete_does_not_promote_an_alternative(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, products_dir = _patch_paths(monkeypatch, tmp_path)
    code = "FB-2204"
    old_path = products_dir / code / "old.webp"
    old_path.parent.mkdir(parents=True)
    old_path.write_bytes(image_bytes("WEBP", (15, 25, 35)))
    old_url = "https://site.test/placeholder.webp"
    product = Product(
        code=code, name="Producto", image_path=f"data/images/products/{code}/old.webp",
        image_url=old_url,
        gallery_images=[{"url": old_url, "image_path": f"data/images/products/{code}/old.webp"}],
    )
    service = ImageReviewService(FakeRepository(product))
    staging_dir.mkdir(parents=True)
    path = staging_dir / "alternative.webp"
    payload = image_bytes("WEBP", (50, 60, 70))
    path.write_bytes(payload)
    option = {
        "url": f"https://site.test/{code}-2.webp",
        "path": "image_review_staging/alternative.webp",
        "hash": hashlib.sha256(payload).hexdigest(),
        "generic": False,
    }
    service.register_candidate(
        code=code, product_name=product.name,
        current_path=product.image_path, current_hash="", current_url=old_url,
        candidate_path=option["path"], candidate_hash=option["hash"],
        candidate_url=option["url"], candidate_options=[option], kind="gallery",
    )
    review_id = service.pending()[0]["id"]
    service.apply_selection(review_id, "delete")
    service.finalize_selected([review_id])

    assert product.image_path == ""
    assert [image["url"] for image in product.gallery_images] == [option["url"]]


def test_pending_gallery_can_gain_missing_primary_without_losing_selection(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    staging_dir.mkdir(parents=True)
    alternative = staging_dir / "alternative.webp"
    alternative_payload = image_bytes("WEBP", (50, 60, 70))
    alternative.write_bytes(alternative_payload)
    product = Product(code="FB-2204", name="Producto")
    service = ImageReviewService(FakeRepository(product))
    option = {
        "url": "https://site.test/FB-2204-2.webp",
        "path": "image_review_staging/alternative.webp",
        "hash": hashlib.sha256(alternative_payload).hexdigest(),
        "generic": False,
    }
    service.register_candidate(
        code=product.code, product_name=product.name,
        current_path="", current_hash="", current_url="",
        candidate_path=option["path"], candidate_hash=option["hash"],
        candidate_url=option["url"], candidate_options=[option], kind="gallery",
    )
    review_id = service.pending()[0]["id"]
    service.apply_selection(review_id, "delete")
    service.exclude_candidate(review_id, option["path"])

    class Downloader:
        def download_staged(self, code, url, staging):
            assert code == product.code
            assert url == "https://site.test/FB-2204.webp"
            destination = Path(staging) / "primary.webp"
            destination.write_bytes(image_bytes("WEBP", (80, 90, 100)))
            return "image_review_staging/primary.webp"

    assert service.add_source_primary_to_pending_gallery(
        review_id, Downloader(), "https://site.test/FB-2204.webp",
        "https://site.test/producto/FB-2204/",
    )
    pending = service.pending()[0]
    assert [item["url"] for item in pending["candidate_options"]] == [
        "https://site.test/FB-2204.webp", option["url"],
    ]
    assert pending["candidate_options"][0]["source_primary"] is True
    assert pending["selected_action"] == "accept_gallery"
    assert pending["remove_current"] is True
    assert pending["excluded_options"] == [option["path"]]


def test_primary_candidate_is_not_lost_when_gallery_supersedes_replacement(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    staged = staging_dir / "primary.webp"
    staged.parent.mkdir(parents=True)
    payload = image_bytes("WEBP", (20, 50, 90))
    staged.write_bytes(payload)
    image_hash = hashlib.sha256(payload).hexdigest()
    product = Product(code="FB-1102", name="Producto nuevo")
    service = ImageReviewService(FakeRepository(product))
    service.begin_batch()
    option = {
        "url": "https://site.test/uploads/primary.webp",
        "path": "image_review_staging/primary.webp",
        "hash": image_hash,
        "generic": False,
    }
    for kind in ("replacement", "gallery"):
        service.register_candidate(
            code=product.code,
            product_name=product.name,
            current_path="", current_hash="", current_url="",
            candidate_path=option["path"],
            candidate_hash=option["hash"],
            candidate_url=option["url"],
            candidate_options=[option], kind=kind,
        )

    records = service.available()
    assert len(records) == 1
    assert records[0]["kind"] == "gallery"
    assert staged.is_file()
    observations = service._read_observations()
    assert any(
        entry.get("kind") == "replacement"
        and entry.get("review_state") == "observed_not_queued"
        and entry.get("not_queued_reason") == "superseded"
        for entry in observations
    )
    assert any(
        entry.get("kind") == "gallery"
        and entry.get("review_state") == "queued"
        for entry in observations
    )


def test_gallery_pass_reuses_primary_candidate_download_from_same_batch(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    staged = staging_dir / "primary.webp"
    staged.parent.mkdir(parents=True)
    payload = image_bytes("WEBP", (20, 50, 90))
    staged.write_bytes(payload)
    image_hash = hashlib.sha256(payload).hexdigest()
    service = ImageReviewService(FakeRepository(None))
    service.begin_batch()
    option = {
        "url": "https://site.test/uploads/primary.webp",
        "path": "image_review_staging/primary.webp",
        "hash": image_hash,
        "generic": False,
    }
    service.register_candidate(
        code="FB-1102", product_name="Producto nuevo",
        current_path="", current_hash="", current_url="",
        candidate_path=option["path"], candidate_hash=image_hash,
        candidate_url=option["url"], candidate_options=[option],
    )

    class NoSecondDownload:
        def download_staged(self, *_args):
            raise AssertionError("The same candidate was downloaded twice")

    reused = service.stage_candidates(NoSecondDownload(), "FB-1102", [option])

    assert len(reused) == 1
    assert reused[0]["path"] == option["path"]
    assert reused[0]["hash"] == image_hash


def test_new_gallery_candidates_download_concurrently_in_source_order(
    monkeypatch, tmp_path,
):
    from threading import Barrier

    _patch_paths(monkeypatch, tmp_path)
    barrier = Barrier(3)

    class ConcurrentDownloader:
        def download_staged(self, _code, url, staging_dir):
            index = int(url.rsplit("-", 1)[-1].split(".")[0])
            barrier.wait(timeout=2)
            path = Path(staging_dir) / f"candidate-{index}.webp"
            path.write_bytes(image_bytes("WEBP", (index * 40, 50, 90)))
            return path.relative_to(tmp_path).as_posix()

    service = ImageReviewService(FakeRepository(None))
    candidates = [
        {"url": f"https://site.test/image-{index}.webp"}
        for index in (1, 2, 3)
    ]

    staged = service.stage_candidates(
        ConcurrentDownloader(), "FB-1102", candidates,
    )

    assert [option["url"] for option in staged] == [
        candidate["url"] for candidate in candidates
    ]


def test_aborted_batch_discards_staged_gallery_image(monkeypatch, tmp_path):
    import hashlib

    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    staged = staging_dir / "aborted.webp"
    staged.parent.mkdir(parents=True)
    payload = image_bytes("WEBP", (20, 50, 90))
    staged.write_bytes(payload)
    product = Product(code="FB-4011", name="Producto")
    service = ImageReviewService(FakeRepository(product))
    batch_id = service.begin_batch()
    option = {
        "url": "https://site.test/uploads/FB-4011.webp",
        "path": "image_review_staging/aborted.webp",
        "hash": hashlib.sha256(payload).hexdigest(),
        "generic": False,
    }
    service.register_candidate(
        code=product.code,
        product_name=product.name,
        current_path="",
        current_hash="",
        current_url="",
        candidate_path=option["path"],
        candidate_hash=option["hash"],
        candidate_url=option["url"],
        candidate_options=[option],
        kind="gallery",
    )

    service.discard_batch(batch_id)

    assert service.pending() == []
    assert not staged.exists()


def test_verified_source_retires_unpublished_pending_gallery_candidates(
    monkeypatch, tmp_path,
):
    import hashlib

    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    staging_dir.mkdir(parents=True)
    product = Product(code="FB-4012", name="Producto")
    service = ImageReviewService(FakeRepository(product))
    options = []
    for index in (1, 2):
        payload = image_bytes("WEBP", (index * 20, 50, 90))
        staged = staging_dir / f"candidate-{index}.webp"
        staged.write_bytes(payload)
        options.append({
            "url": f"https://site.test/uploads/FB-4012-{index}.webp",
            "path": f"image_review_staging/candidate-{index}.webp",
            "hash": hashlib.sha256(payload).hexdigest(),
            "generic": False,
        })
    service.register_candidate(
        code=product.code,
        product_name=product.name,
        current_path="",
        current_hash="",
        current_url="",
        candidate_path=options[0]["path"],
        candidate_hash=options[0]["hash"],
        candidate_url=options[0]["url"],
        candidate_options=options,
        kind="gallery",
    )

    service.reconcile_gallery_source(product.code, {options[1]["url"]})

    pending = service.pending()
    assert len(pending) == 1
    assert pending[0]["candidate_url"] == options[1]["url"]
    assert not (staging_dir / "candidate-1.webp").exists()

    service.reconcile_gallery_source(product.code, set())

    assert service.pending() == []
    assert not (staging_dir / "candidate-2.webp").exists()


def test_image_review_keeps_manual_only_record_pending(
    monkeypatch,
    tmp_path,
):
    staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    current = Product(
        code="FB-4010",
        name="Gota Antiestrés",
        image_path="data/images/products/FB-4010.webp",
        image_hash="old-hash",
        image_url="https://site.test/uploads/Logo-Facundo-2026.webp",
    )
    service = ImageReviewService(FakeRepository(current))

    service.register_candidate(
        code="FB-4010",
        product_name="Gota Antiestrés",
        current_path=current.image_path,
        current_hash=current.image_hash,
        current_url=current.image_url,
        candidate_path="",
        candidate_hash="",
        candidate_url="",
        candidate_options=[],
        allow_manual_only=True,
    )

    pending = service.pending()

    assert len(pending) == 1
    assert pending[0]["manual_only"] is True
    assert pending[0]["candidate_options"] == []
    assert not staging_dir.exists()


def test_image_review_allows_selecting_a_second_gallery_candidate(
    monkeypatch,
    tmp_path,
):
    staging_dir, products_dir = _patch_paths(monkeypatch, tmp_path)
    current_path = products_dir / "FB-4010.webp"
    first_path = staging_dir / "first.webp"
    second_path = staging_dir / "second.webp"
    products_dir.mkdir(parents=True)
    staging_dir.mkdir(parents=True)
    current_path.write_bytes(image_bytes("WEBP", (1, 2, 3)))
    first_path.write_bytes(image_bytes("WEBP", (4, 5, 6)))
    second_path.write_bytes(image_bytes("WEBP", (7, 8, 9)))

    current = Product(
        code="FB-4010",
        name="Gota Antiestrés",
        image_path="data/images/products/FB-4010.webp",
        image_hash="old-hash",
        image_url="https://site.test/old.webp",
    )
    service = ImageReviewService(FakeRepository(current))
    service.register_candidate(
        code="FB-4010",
        product_name="Gota Antiestrés",
        current_path=current.image_path,
        current_hash=current.image_hash,
        current_url=current.image_url,
        candidate_path=str(
            first_path.relative_to(tmp_path).as_posix()
        ),
        candidate_hash="first-hash",
        candidate_url="https://site.test/first.webp",
        candidate_options=[
            {
                "path": str(first_path.relative_to(tmp_path)).replace("\\", "/"),
                "hash": "first-hash",
                "url": "https://site.test/first.webp",
                "score": 400,
                "exact_code": False,
                "generic": False,
                "gallery": True,
            },
            {
                "path": str(second_path.relative_to(tmp_path)).replace("\\", "/"),
                "hash": "second-hash",
                "url": "https://site.test/second.webp",
                "score": 390,
                "exact_code": False,
                "generic": False,
                "gallery": True,
            },
        ],
    )

    record_id = service.pending()[0]["id"]
    result = service.apply_selection(
        record_id,
        "candidate",
        manual_path="image_review_staging/second.webp",
    )

    assert result["selected"] is True
    pending = service.pending()[0]
    assert pending["selected_action"] == "candidate"
    assert pending["selected_path"] == "image_review_staging/second.webp"
    assert pending["selected_url"] == "https://site.test/second.webp"


def test_image_review_defers_gallery_dismissal_until_batch_finishes(
    monkeypatch,
    tmp_path,
):
    _staging_dir, _products_dir = _patch_paths(monkeypatch, tmp_path)
    gallery_dir = tmp_path / "data" / "images" / "gallery" / "FB-4010"
    monkeypatch.setattr(module, "IMAGE_GALLERY_DIR", tmp_path / "data" / "images" / "gallery")
    gallery_dir.mkdir(parents=True)
    first = gallery_dir / "FB-4010-01.webp"
    second = gallery_dir / "FB-4010-02.webp"
    first.write_bytes(image_bytes("WEBP", (10, 20, 30)))
    second.write_bytes(image_bytes("WEBP", (40, 50, 60)))

    current = Product(
        code="FB-4010",
        name="Gota Antiestrés",
        image_path="data/images/products/FB-4010.webp",
        image_hash="old-hash",
        image_url="https://site.test/one.webp",
        gallery_images=[
            {
                "url": "https://site.test/one.webp",
                "image_path": "data/images/gallery/FB-4010/FB-4010-01.webp",
                "image_hash": "first",
                "position": 1,
                "source": "woocommerce-gallery",
            },
            {
                "url": "https://site.test/two.webp",
                "image_path": "data/images/gallery/FB-4010/FB-4010-02.webp",
                "image_hash": "second",
                "position": 2,
                "source": "woocommerce-gallery",
            },
        ],
    )

    def cleanup_unreferenced():
        references = {
            Path(module.resolve_data_path(image.get("image_path", ""))).resolve()
            for image in current.gallery_images
            if image.get("image_path")
        }
        if current.image_path:
            references.add(
                Path(module.resolve_data_path(current.image_path)).resolve()
            )
        for path in (first, second):
            if path.resolve() not in references:
                path.unlink(missing_ok=True)
        return []

    service = ImageReviewService(
        FakeRepository(current),
        image_cleanup=cleanup_unreferenced,
    )
    batch = service.begin_batch()
    service.register_candidate(
        code="FB-4010",
        product_name="Gota Antiestrés",
        current_path=current.image_path,
        current_hash=current.image_hash,
        current_url=current.image_url,
        candidate_path="data/images/gallery/FB-4010/FB-4010-01.webp",
        candidate_hash="first",
        candidate_url="https://site.test/one.webp",
        candidate_options=[
            {
                "path": "data/images/gallery/FB-4010/FB-4010-01.webp",
                "hash": "first",
                "url": "https://site.test/one.webp",
                "gallery": True,
            },
            {
                "path": "data/images/gallery/FB-4010/FB-4010-02.webp",
                "hash": "second",
                "url": "https://site.test/two.webp",
                "gallery": True,
            },
        ],
        kind="gallery",
    )

    record_id = service.available()[0]["id"]
    result = service.apply_selection(record_id, "dismiss_gallery")

    assert result["selected"] is True
    assert service.available()[0]["status"] == "staged"
    assert current.gallery_images
    assert first.exists()
    assert second.exists()

    service.finalize_batch(batch)
    service.apply_approved(batch)

    assert current.gallery_images == []
    assert not first.exists()
    assert not second.exists()
    assert service.pending() == []


def test_image_review_excluded_gallery_candidate_is_removed_only_on_apply(
    monkeypatch,
    tmp_path,
):
    _staging_dir, products_dir = _patch_paths(monkeypatch, tmp_path)
    gallery_dir = tmp_path / "data" / "images" / "gallery" / "FB-4010"
    monkeypatch.setattr(
        module,
        "IMAGE_GALLERY_DIR",
        tmp_path / "data" / "images" / "gallery",
    )
    gallery_dir.mkdir(parents=True)
    products_dir.mkdir(parents=True)
    first = gallery_dir / "FB-4010-01.webp"
    second = gallery_dir / "FB-4010-02.webp"
    first.write_bytes(image_bytes("WEBP", (10, 20, 30)))
    second.write_bytes(image_bytes("WEBP", (40, 50, 60)))

    current = Product(
        code="FB-4010",
        name="Gota Antiestrés",
        image_path="data/images/products/FB-4010.webp",
        image_hash="old-hash",
        image_url="https://site.test/old.webp",
        gallery_images=[
            {
                "url": "https://site.test/first.webp",
                "image_path": "data/images/gallery/FB-4010/FB-4010-01.webp",
                "image_hash": "first",
                "position": 1,
                "source": "woocommerce-gallery",
            },
            {
                "url": "https://site.test/second.webp",
                "image_path": "data/images/gallery/FB-4010/FB-4010-02.webp",
                "image_hash": "second",
                "position": 2,
                "source": "woocommerce-gallery",
            },
        ],
    )

    def cleanup_unreferenced():
        references = {
            Path(module.resolve_data_path(image.get("image_path", ""))).resolve()
            for image in current.gallery_images
            if image.get("image_path")
        }
        if current.image_path:
            references.add(
                Path(module.resolve_data_path(current.image_path)).resolve()
            )
        for path in (first, second):
            if path.resolve() not in references:
                path.unlink(missing_ok=True)
        return []

    service = ImageReviewService(
        FakeRepository(current),
        image_cleanup=cleanup_unreferenced,
    )
    service.register_candidate(
        code="FB-4010",
        product_name="Gota Antiestrés",
        current_path=current.image_path,
        current_hash=current.image_hash,
        current_url=current.image_url,
        candidate_path="data/images/gallery/FB-4010/FB-4010-01.webp",
        candidate_hash="first",
        candidate_url="https://site.test/first.webp",
        candidate_options=[
            {
                "path": "data/images/gallery/FB-4010/FB-4010-01.webp",
                "hash": "first",
                "url": "https://site.test/first.webp",
                "gallery": True,
            },
            {
                "path": "data/images/gallery/FB-4010/FB-4010-02.webp",
                "hash": "second",
                "url": "https://site.test/second.webp",
                "gallery": True,
            },
        ],
        kind="gallery",
    )
    review_id = service.pending()[0]["id"]

    service.exclude_candidate(
        review_id,
        "data/images/gallery/FB-4010/FB-4010-02.webp",
    )

    assert len(current.gallery_images) == 2
    assert second.exists()

    result = service.finalize_selected([review_id])

    assert result[0]["changed"] is True
    assert [
        image["url"]
        for image in current.gallery_images
    ] == ["https://site.test/first.webp"]
    canonical = Path(
        module.resolve_data_path(current.gallery_images[0]["image_path"])
    )
    assert canonical.is_file()
    assert not first.exists()
    assert not second.exists()
    assert service.pending() == []
