
from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    String
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Incidente(Base):
    __tablename__ = "incidentes"

    # ==========================================
    # COLUNAS
    # ==========================================

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    iniciado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    encerrado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    duracao_segundos: Mapped[float | None] = mapped_column(
        Float,
        nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="aberto",
        nullable=False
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
        back_populates="incidentes"
    )

    # ==========================================
    # REPRESENTAÇÃO
    # ==========================================

    def __repr__(self):
        return (
            f"<Incidente(id={self.id}, "
            f"alvo_id={self.alvo_id}, "
            f"status='{self.status}', "
            f"iniciado_em={self.iniciado_em}, "
            f"encerrado_em={self.encerrado_em})>"
        )
