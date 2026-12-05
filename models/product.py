from dataclasses import dataclass, field


@dataclass
class Product:
    """Modelo principal del catálogo. Compatible con CRUD y sincronización."""

    code: str
    name: str

    price: float = 0

    category: str = ""
    description: str = ""

    price_sample: float = 0
    price_hundred: float = 0
    price_thousand: float = 0

    stock: int = 0

    color_stock: dict[str, int] = field(default_factory=dict)

    image_url: str = ""
    image_path: str = ""
    image_hash: str = ""
    gallery_images: list[dict[str, object]] = field(default_factory=list)

    content_hash: str = ""

    product_id: int | None = None

    # HTTP validators used to revalidate cached primary images cheaply.
    image_etag: str = ""
    image_last_modified: str = ""
    image_checked_at: str = ""
    description_html: str = ""
    description_is_authoritative: bool = False
    # Transient source evidence used only while synchronizing the catalog.
    source_gallery_urls: list[str] = field(default_factory=list, repr=False, compare=False)
    source_gallery_verified: bool = field(default=False, repr=False, compare=False)

    @property
    def id(self) -> int | None:
        return self.product_id

    @id.setter
    def id(self, value: int | None) -> None:
        self.product_id = value

    def validate(self) -> list[str]:
        errors: list[str] = []

        if not self.code.strip():
            errors.append("El código es obligatorio")
        if not self.name.strip():
            errors.append("El nombre es obligatorio")
        if self.price < 0:
            errors.append("El precio no puede ser negativo")
        if self.price_sample < 0:
            errors.append("El precio muestra no puede ser negativo")
        if self.price_hundred < 0:
            errors.append("El precio ciento no puede ser negativo")
        if self.price_thousand < 0:
            errors.append("El precio millar no puede ser negativo")
        if self.stock < 0:
            errors.append("El stock no puede ser negativo")

        return errors

    def normalize(self) -> "Product":
        self.code = self.code.strip()
        self.name = self.name.strip()
        self.category = str(self.category).strip()
        self.description = self.description.strip()
        self.description_html = str(self.description_html or "").strip()
        self.color_stock = {
            str(color).strip(): max(int(stock), 0)
            for color, stock in self.color_stock.items()
            if str(color).strip()
        }
        self.image_url = self.image_url.strip()
        self.image_path = self.image_path.strip()
        self.image_hash = self.image_hash.strip()
        self.image_etag = self.image_etag.strip()
        self.image_last_modified = self.image_last_modified.strip()
        self.image_checked_at = self.image_checked_at.strip()
        self.gallery_images = [
            dict(image)
            for image in list(self.gallery_images or [])
            if isinstance(image, dict)
            and str(image.get("image_path", image.get("path", "")) or "").strip()
        ]
        self.content_hash = self.content_hash.strip()
        return self

    def is_valid(self) -> bool:
        return len(self.validate()) == 0
