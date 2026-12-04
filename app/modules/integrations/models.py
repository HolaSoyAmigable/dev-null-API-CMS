"""Link between a post and the page generated for it by the static site generator."""

from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, utcnow


class StaticPage(Base):
    __tablename__ = "static_pages"

    post_id: Mapped[int] = mapped_column(
        ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True
    )
    page_id: Mapped[str] = mapped_column(String(64))
    # published | generating | archived
    status: Mapped[str] = mapped_column(String(20), default="generating")
    # SHA-256 del último snapshot enviado: evita recompilar si el contenido no cambió.
    payload_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
