
from sqlalchemy import (
    String,
    Integer,
    Boolean,
    ForeignKey
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Alvo(Base):
    __tablename__ = "alvos"

    # ==========================================
    # COLUNAS
    # ==========================================

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    nome: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    tipo: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    endereco: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    porta: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )

    ativo: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    # ==========================================
    # CHAVE ESTRANGEIRA
    # ==========================================

    sonda_id: Mapped[int] = mapped_column(
        ForeignKey("sondas.id"),
        nullable=False,
        index=True
    )

    # ==========================================
    # RELACIONAMENTOS
    # ==========================================

    sonda: Mapped["Sonda"] = relationship(
        "Sonda",
        back_populates="alvos"
    )

    medicoes: Mapped[list["Medicao"]] = relationship(
        "Medicao",
        back_populates="alvo"
    )

    incidentes: Mapped[list["Incidente"]] = relationship(
        "Incidente",
        back_populates="alvo"
    )

    # ==========================================
    # REPRESENTAÇÃO
    # ==========================================

    def __repr__(self):
        return (
            f"<Alvo(id={self.id}, "
            f"nome='{self.nome}', "
            f"tipo='{self.tipo}', "
            f"ativo={self.ativo})>"
        )
