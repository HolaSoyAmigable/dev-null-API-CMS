"""Site settings schemas."""

from pydantic import BaseModel, Field, HttpUrl, field_validator

DEFAULT_PORTFOLIO_HEADLINE = "Desarrollador de software"
DEFAULT_PORTFOLIO_DESCRIPTION = (
    "Construyo aplicaciones web, servicios backend y herramientas de software con foco en "
    "claridad técnica, rendimiento y buenas prácticas."
)
DEFAULT_PORTFOLIO_PHOTO_URL = ""


class SocialLink(BaseModel):
    label: str = Field(min_length=1, max_length=50)
    url: HttpUrl


class PortfolioLanguage(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    tag: str = Field(default="", max_length=20)
    summary: str = Field(default="", max_length=200)


def _default_portfolio_languages() -> list[PortfolioLanguage]:
    return [
        PortfolioLanguage(
            name="Java",
            tag="JAVA",
            summary="Desarrollo backend orientado a objetos, APIs y arquitectura estructurada.",
        ),
        PortfolioLanguage(
            name="JavaScript",
            tag="JS",
            summary="Aplicaciones web interactivas, frontend moderno y ecosistema Node.",
        ),
        PortfolioLanguage(
            name="MySQL",
            tag="SQL",
            summary="Modelado relacional, consultas optimizadas e integridad de datos.",
        ),
        PortfolioLanguage(
            name="C",
            tag="C",
            summary="Programación de bajo nivel, gestión de memoria y fundamentos de sistemas.",
        ),
        PortfolioLanguage(
            name="C++",
            tag="C++",
            summary="Estructuras de datos, algoritmos y software enfocado en rendimiento.",
        ),
        PortfolioLanguage(
            name="Python",
            tag="PY",
            summary="Backend, automatización, scripting y servicios REST.",
        ),
        PortfolioLanguage(
            name="HTML",
            tag="HTML",
            summary="Maquetación semántica, accesibilidad y estructura de interfaces web.",
        ),
    ]


class PortfolioSettings(BaseModel):
    """Configurable content for the public /portfolio landing page."""

    headline: str = Field(default=DEFAULT_PORTFOLIO_HEADLINE, max_length=150)
    description: str = Field(default=DEFAULT_PORTFOLIO_DESCRIPTION, max_length=2000)
    photo_url: str = Field(default=DEFAULT_PORTFOLIO_PHOTO_URL, max_length=500)
    languages: list[PortfolioLanguage] = Field(
        default_factory=_default_portfolio_languages,
        max_length=30,
    )

    @field_validator("photo_url")
    @classmethod
    def validate_photo_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("La URL de la foto no puede contener espacios.")
        if cleaned.startswith("/") and not cleaned.startswith("//"):
            return cleaned
        if cleaned.startswith(("http://", "https://")):
            return cleaned
        raise ValueError("Debe ser una ruta relativa (/...) o una URL http(s).")


class SiteSettings(BaseModel):
    """Every configurable setting with its expected type."""

    site_name: str = Field(default="dev/null", min_length=1, max_length=100)
    author_name: str = Field(default="[TU NOMBRE]", min_length=1, max_length=150)
    short_bio: str = Field(default="", max_length=500)
    social_links: list[SocialLink] = Field(default_factory=list)
    about_md: str = ""
    portfolio: PortfolioSettings = Field(default_factory=PortfolioSettings)


class SiteSettingsUpdate(BaseModel):
    site_name: str | None = Field(default=None, min_length=1, max_length=100)
    author_name: str | None = Field(default=None, min_length=1, max_length=150)
    short_bio: str | None = Field(default=None, max_length=500)
    social_links: list[SocialLink] | None = None
    about_md: str | None = None
    portfolio: PortfolioSettings | None = None
