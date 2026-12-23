# Será usado para definir os comandos do SQLAlchemy nas Rotas
# sem que seja necessário injetar comandos diretamente em routes.py


from datetime import datetime, timezone
from threading import RLock

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Sonda, Alvo, Medicao, Incidente


# ============================================================
# CONFIGURACOES
# ============================================================

TIPOS_PERMITIDOS = ("tcp", "dns", "http")

# Evita concorrencia entre operacoes de escrita deste processo.
# Cada operacao continua utilizando sua propria sessao SQLAlchemy.
repository_lock = RLock()


# ============================================================
# VALIDACOES E FUNCOES AUXILIARES
# ============================================================

def validar_texto(valor, campo, limite=255):
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError("%s precisa ser um texto nao vazio." % campo)

    valor = valor.strip()

    if len(valor) > limite:
        raise ValueError("%s ultrapassa %d caracteres." % (campo, limite))

    return valor


def validar_porta(porta):
    if porta is None:
        return None

    if isinstance(porta, bool):
        raise ValueError("Porta invalida.")

    try:
        porta = int(porta)
    except (TypeError, ValueError):
        raise ValueError("Porta precisa ser um numero inteiro.")

    if not 1 <= porta <= 65535:
        raise ValueError("Porta deve estar entre 1 e 65535.")

    return porta


def normalizar_utc(data):
    """
    O SQLite pode devolver datetimes sem informacao de fuso,
    mesmo quando DateTime(timezone=True) foi utilizado.
    Interpretamos esses valores como UTC.
    """
    if data.tzinfo is None:
        data = data.replace(tzinfo=timezone.utc)

    return data.astimezone(timezone.utc)


# ============================================================
# SONDA - CREATE / READ / UPDATE
# ============================================================

def criar_sonda(device_id, nome=None):
    device_id = validar_texto(device_id, "device_id", 100)

    if nome is None:
        nome = device_id
    else:
        nome = validar_texto(nome, "nome", 100)

    with repository_lock:
        with SessionLocal.begin() as session:
            existente = session.scalar(
                select(Sonda).where(Sonda.device_id == device_id)
            )

            if existente:
                return existente

            sonda = Sonda(
                device_id=device_id,
                nome=nome
            )

            session.add(sonda)
            session.flush()

            return sonda


def obter_sonda_por_id(sonda_id):
    with SessionLocal() as session:
        return session.get(Sonda, sonda_id)


def obter_sonda_por_device_id(device_id):
    with SessionLocal() as session:
        return session.scalar(
            select(Sonda).where(Sonda.device_id == device_id)
        )


def listar_sondas():
    with SessionLocal() as session:
        return list(
            session.scalars(
                select(Sonda).order_by(Sonda.id)
            ).all()
        )


def atualizar_sonda(sonda_id, nome):
    nome = validar_texto(nome, "nome", 100)

    with repository_lock:
        with SessionLocal.begin() as session:
            sonda = session.get(Sonda, sonda_id)

            if sonda is None:
                return False

            sonda.nome = nome
            return True


# ============================================================
# ALVO - CREATE / READ / UPDATE / DESATIVAR
# ============================================================

def _obter_ou_criar_alvo(
    session,
    sonda_id,
    nome,
    tipo,
    endereco,
    porta=None
):
    nome = validar_texto(nome, "target", 100)
    tipo = validar_texto(tipo, "type", 20).lower()
    endereco = validar_texto(endereco, "endpoint", 255)
    porta = validar_porta(porta)

    if tipo not in TIPOS_PERMITIDOS:
        raise ValueError("Tipo de alvo desconhecido: %s" % tipo)

    alvo = session.scalar(
        select(Alvo).where(
            Alvo.sonda_id == sonda_id,
            Alvo.nome == nome
        )
    )

    if alvo:
        # Nao alteramos silenciosamente a identidade de um alvo
        # que ja possui historico de medicoes e incidentes.
        if (
            alvo.tipo != tipo
            or alvo.endereco != endereco
            or alvo.porta != porta
        ):
            raise ValueError(
                "A configuracao do alvo '%s' mudou. "
                "Utilize outro nome para cadastrar a nova configuracao "
                "ou atualize o cadastro conscientemente." % nome
            )

        return alvo

    alvo = Alvo(
        nome=nome,
        tipo=tipo,
        endereco=endereco,
        porta=porta,
        sonda_id=sonda_id,
        ativo=True
    )

    session.add(alvo)
    session.flush()

    return alvo


def criar_alvo(sonda_id, nome, tipo, endereco, porta=None):
    with repository_lock:
        with SessionLocal.begin() as session:
            sonda = session.get(Sonda, sonda_id)

            if sonda is None:
                raise ValueError("Sonda nao encontrada.")

            return _obter_ou_criar_alvo(
                session,
                sonda_id,
                nome,
                tipo,
                endereco,
                porta
            )


def obter_alvo(alvo_id):
    with SessionLocal() as session:
        return session.get(Alvo, alvo_id)


def listar_alvos(sonda_id=None, incluir_inativos=True):
    consulta = select(Alvo)

    if sonda_id is not None:
        consulta = consulta.where(Alvo.sonda_id == sonda_id)

    if not incluir_inativos:
        consulta = consulta.where(Alvo.ativo.is_(True))

    consulta = consulta.order_by(Alvo.id)

    with SessionLocal() as session:
        return list(session.scalars(consulta).all())


def atualizar_alvo(
    alvo_id,
    nome=None,
    tipo=None,
    endereco=None,
    porta=None
):
    with repository_lock:
        with SessionLocal.begin() as session:
            alvo = session.get(Alvo, alvo_id)

            if alvo is None:
                return False

            if nome is not None:
                alvo.nome = validar_texto(nome, "nome", 100)

            if tipo is not None:
                tipo = validar_texto(tipo, "tipo", 20).lower()

                if tipo not in TIPOS_PERMITIDOS:
                    raise ValueError("Tipo de alvo invalido.")

                alvo.tipo = tipo

            if endereco is not None:
                alvo.endereco = validar_texto(
                    endereco, "endereco", 255
                )

            # Permite remover a porta passando explicitamente None.
            if porta is not None:
                alvo.porta = validar_porta(porta)

            return True


def desativar_alvo(alvo_id):
    """
    Desativa o alvo sem excluir seu historico.
    """
    with repository_lock:
        with SessionLocal.begin() as session:
            alvo = session.get(Alvo, alvo_id)

            if alvo is None:
                return False

            alvo.ativo = False
            return True


# ============================================================
# MEDICOES - CREATE / READ
# ============================================================

def obter_medicao(medicao_id):
    with SessionLocal() as session:
        return session.get(Medicao, medicao_id)


def listar_medicoes(alvo_id=None, limite=100):
    if not isinstance(limite, int) or isinstance(limite, bool):
        raise ValueError("Limite precisa ser um numero inteiro.")

    if limite < 1:
        raise ValueError("Limite precisa ser maior que zero.")

    consulta = select(Medicao)

    if alvo_id is not None:
        consulta = consulta.where(Medicao.alvo_id == alvo_id)

    consulta = (
        consulta
        .order_by(Medicao.realizada_em.desc())
        .limit(limite)
    )

    with SessionLocal() as session:
        return list(session.scalars(consulta).all())


# ============================================================
# INCIDENTES - READ
# ============================================================

def obter_incidente(incidente_id):
    with SessionLocal() as session:
        return session.get(Incidente, incidente_id)


def listar_incidentes(alvo_id=None, status=None, limite=100):
    if not isinstance(limite, int) or isinstance(limite, bool):
        raise ValueError("Limite precisa ser um numero inteiro.")

    if limite < 1:
        raise ValueError("Limite precisa ser maior que zero.")

    consulta = select(Incidente)

    if alvo_id is not None:
        consulta = consulta.where(
            Incidente.alvo_id == alvo_id
        )

    if status is not None:
        if status not in ("aberto", "encerrado"):
            raise ValueError("Status de incidente invalido.")

        consulta = consulta.where(
            Incidente.status == status
        )

    consulta = (
        consulta
        .order_by(Incidente.iniciado_em.desc())
        .limit(limite)
    )

    with SessionLocal() as session:
        return list(session.scalars(consulta).all())


# ============================================================
# PERSISTENCIA DAS MEDICOES DA BITDOGLAB
# ============================================================

def registrar_medicao(resultado):
    """
    Recebe uma medicao validada pelo servidor TCP.

    1. Localiza ou cadastra a sonda.
    2. Localiza ou cadastra o alvo.
    3. Registra a medicao.
    4. Abre ou encerra um incidente, quando necessario.

    Todas as operacoes sao executadas em uma unica transacao.
    """

    if not isinstance(resultado, dict):
        raise ValueError("Resultado precisa ser um dicionario.")

    device_id = validar_texto(
        resultado.get("device_id"),
        "device_id",
        100
    )

    nome_alvo = validar_texto(
        resultado.get("target"),
        "target",
        100
    )

    tipo = validar_texto(
        resultado.get("type"),
        "type",
        20
    ).lower()

    if tipo not in TIPOS_PERMITIDOS:
        raise ValueError("Tipo de monitoramento invalido.")

    sucesso = resultado.get("ok")

    if not isinstance(sucesso, bool):
        raise ValueError("O campo ok precisa ser booleano.")

    # O firmware deve enviar o host ou URL testado.
    endereco = validar_texto(
        resultado.get("endpoint"),
        "endpoint",
        255
    )

    porta = validar_porta(resultado.get("port"))

    latencia = resultado.get("latency_ms")

    if latencia is not None:
        if isinstance(latencia, bool) or not isinstance(
            latencia, (int, float)
        ):
            raise ValueError("latency_ms precisa ser numerico.")

        if latencia < 0:
            raise ValueError("latency_ms nao pode ser negativo.")

        latencia = float(latencia)

    codigo = resultado.get("status_code")

    if codigo is not None:
        if isinstance(codigo, bool) or not isinstance(codigo, int):
            raise ValueError("status_code precisa ser inteiro.")

    mensagem = resultado.get("error")

    if mensagem is not None:
        mensagem = str(mensagem)[:255]

    agora = datetime.now(timezone.utc)

    with repository_lock:
        with SessionLocal.begin() as session:

            # ------------------------------------------
            # 1. LOCALIZAR OU CADASTRAR A SONDA
            # ------------------------------------------

            sonda = session.scalar(
                select(Sonda).where(
                    Sonda.device_id == device_id
                )
            )

            if sonda is None:
                sonda = Sonda(
                    device_id=device_id,
                    nome=device_id
                )

                session.add(sonda)
                session.flush()

            # ------------------------------------------
            # 2. LOCALIZAR OU CADASTRAR O ALVO
            # ------------------------------------------

            alvo = _obter_ou_criar_alvo(
                session=session,
                sonda_id=sonda.id,
                nome=nome_alvo,
                tipo=tipo,
                endereco=endereco,
                porta=porta
            )

            # ------------------------------------------
            # 3. REGISTRAR A MEDICAO
            # ------------------------------------------

            medicao = Medicao(
                alvo_id=alvo.id,
                sucesso=sucesso,
                latencia_ms=latencia,
                codigo_resposta=codigo,
                mensagem=mensagem,
                realizada_em=agora
            )

            session.add(medicao)
            session.flush()

            # ------------------------------------------
            # 4. LOCALIZAR INCIDENTE ABERTO
            # ------------------------------------------

            incidente_aberto = session.scalar(
                select(Incidente)
                .where(
                    Incidente.alvo_id == alvo.id,
                    Incidente.status == "aberto"
                )
                .order_by(Incidente.iniciado_em.desc())
            )

            incidente_id = None
            acao_incidente = None

            # ------------------------------------------
            # 5. GERENCIAR INCIDENTES
            # ------------------------------------------

            if not sucesso:

                # Primeira falha: abre um incidente.
                if incidente_aberto is None:
                    incidente = Incidente(
                        alvo_id=alvo.id,
                        iniciado_em=agora,
                        status="aberto"
                    )

                    session.add(incidente)
                    session.flush()

                    incidente_id = incidente.id
                    acao_incidente = "aberto"

                else:
                    incidente_id = incidente_aberto.id
                    acao_incidente = "permanece_aberto"

            else:

                # Recuperacao: encerra o incidente existente.
                if incidente_aberto is not None:
                    inicio = normalizar_utc(
                        incidente_aberto.iniciado_em
                    )

                    duracao = (agora - inicio).total_seconds()

                    incidente_aberto.encerrado_em = agora
                    incidente_aberto.duracao_segundos = max(
                        0.0, duracao
                    )
                    incidente_aberto.status = "encerrado"

                    incidente_id = incidente_aberto.id
                    acao_incidente = "encerrado"

            # ------------------------------------------
            # 6. RETORNAR RESUMO DA OPERACAO
            # ------------------------------------------

            return {
                "medicao_id": medicao.id,
                "sonda_id": sonda.id,
                "alvo_id": alvo.id,
                "incidente_id": incidente_id,
                "acao_incidente": acao_incidente
            }
