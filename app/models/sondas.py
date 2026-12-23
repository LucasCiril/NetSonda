
from datetime import datetime, timezone

from sqlalchemy import String, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Sonda(Base):
    __tablename__ = "sondas"

    # ==========================================
    # COLUNAS
    # ==========================================

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    device_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True
    )

    nome: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    criada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # ==========================================
    # RELACIONAMENTOS
    # ==========================================

    alvos: Mapped[list["Alvo"]] = relationship(
        "Alvo",
        back_populates="sonda"
    )

    # ==========================================
    # REPRESENTAÇÃO
    # ==========================================

    def __repr__(self):
        return (
            f"<Sonda(id={self.id}, "
            f"device_id='{self.device_id}', "
            f"nome='{self.nome}')>"
        )
