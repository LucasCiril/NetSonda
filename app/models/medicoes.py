
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Medicao(Base):
    __tablename__ = "medicoes"

    # ==========================================
    # COLUNAS
    # ==========================================

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    sucesso: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False
    )

    latencia_ms: Mapped[float | None] = mapped_column(
        Float,
        nullable=True
    )

    codigo_resposta: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )

    mensagem: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    realizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    # ==========================================
    # CHAVE ESTRANGEIRA
    # ==========================================

    alvo_id: Mapped[int] = mapped_column(
        ForeignKey("alvos.id"),
        nullable=False,
        index=True
    )

    # ==========================================
    # RELACIONAMENTOS
    # ==========================================

    alvo: Mapped["Alvo"] = relationship(
        "Alvo",
        back_populates="medicoes"
    )

    # ==========================================
    # REPRESENTAÇÃO
    # ==========================================

    def __repr__(self):
        return (
            f"<Medicao(id={self.id}, "
            f"alvo_id={self.alvo_id}, "
            f"sucesso={self.sucesso}, "
            f"latencia_ms={self.latencia_ms})>"
        )
