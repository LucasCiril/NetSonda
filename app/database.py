
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker


# ==========================================
# CAMINHOS
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent

INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = INSTANCE_DIR / "netsonda.db"


# ==========================================
# CONFIGURAÇÃO DO SQLITE
# ==========================================

DATABASE_URL = URL.create(
    drivername="sqlite",
    database=str(DATABASE_PATH)
)

engine = create_engine(
    DATABASE_URL,
    connect_args={
        "check_same_thread": False
    },
    echo=False
)


# ==========================================
# CHAVES ESTRANGEIRAS
# ==========================================

@event.listens_for(engine, "connect")
def configurar_sqlite(connection, record):
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


# ==========================================
# SESSÕES
# ==========================================

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False
)


# ==========================================
# BASE DECLARATIVA
# ==========================================

class Base(DeclarativeBase):
    pass


# ==========================================
# INICIALIZAÇÃO DO BANCO
# ==========================================

def init_db():

    # Importação local para evitar importação circular
    from app.models import (
        Sonda,
        Alvo,
        Medicao,
        Incidente
    )

    Base.metadata.create_all(bind=engine)
