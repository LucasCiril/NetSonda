
import hmac
import json
import os
import socket
import threading
import time

from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.exc import SQLAlchemyError

from app.repository import registrar_medicao


# ============================================================
# NETSONDA - SERVIDOR TCP
# ============================================================
#
# Responsabilidades:
#   1. Receber conexoes TCP das BitDogLab.
#   2. Autenticar os dispositivos pelo token.
#   3. Receber mensagens no formato NDJSON.
#   4. Validar os resultados recebidos.
#   5. Encaminhar os resultados ao repository.py.
#
# A persistencia no SQLite e responsabilidade exclusiva
# do repository.py.
#
# ============================================================


# ============================================================
# CONFIGURACAO
# ============================================================

ROOT_DIR = Path(__file__).resolve().parent.parent

load_dotenv(ROOT_DIR / ".env")

HOST = "0.0.0.0"
PORTA = 5555

TAMANHO_BUFFER = 4096
TAMANHO_MAXIMO_MENSAGEM = 128 * 1024
TIMEOUT_SOCKET_S = 1.0
TEMPO_LIMITE_AUTENTICACAO_S = 10

TIPOS_PERMITIDOS = ("tcp", "dns", "http")


# ============================================================
# AUTENTICACAO
# ============================================================

TOKENS_DISPOSITIVOS = {}


def carregar_tokens():
    """
    Carrega o mapa device_id -> token do arquivo .env.

    Exemplo:
    DEVICE_TOKENS_JSON={"bitdoglab-01":"TOKEN_FORTE"}
    """

    global TOKENS_DISPOSITIVOS

    texto = os.environ.get("DEVICE_TOKENS_JSON", "").strip()

    if not texto:
        raise RuntimeError(
            "DEVICE_TOKENS_JSON nao foi definido no arquivo .env."
        )

    try:
        dados = json.loads(texto)

    except json.JSONDecodeError as erro:
        raise RuntimeError(
            "DEVICE_TOKENS_JSON nao contem JSON valido."
        ) from erro

    if not isinstance(dados, dict) or not dados:
        raise RuntimeError(
            "DEVICE_TOKENS_JSON precisa ser um objeto JSON nao vazio."
        )

    tokens = {}

    for device_id, token in dados.items():

        if not isinstance(device_id, str) or not device_id.strip():
            raise RuntimeError("Existe um device_id invalido no .env.")

        if not isinstance(token, str) or not token.strip():
            raise RuntimeError(
                "Existe um token vazio para o dispositivo %s." % device_id
            )

        tokens[device_id] = token

    TOKENS_DISPOSITIVOS = tokens

    print(
        "[AUTH] Dispositivos autorizados:",
        ", ".join(sorted(TOKENS_DISPOSITIVOS.keys()))
    )


def autenticar_primeira_mensagem(linha):
    """
    Valida a primeira mensagem recebida pelo servidor.

    Retorna o device_id se a autenticacao for valida.
    Retorna None em caso de falha.
    """

    try:
        mensagem = json.loads(linha.decode("utf-8"))

    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(mensagem, dict):
        return None

    if mensagem.get("kind") != "hello":
        return None

    device_id = mensagem.get("device_id")
    token_recebido = mensagem.get("token")

    if not isinstance(device_id, str):
        return None

    if not isinstance(token_recebido, str):
        return None

    token_esperado = TOKENS_DISPOSITIVOS.get(device_id)

    if token_esperado is None:
        return None

    # Comparacao segura dos tokens.
    if not hmac.compare_digest(token_recebido, token_esperado):
        return None

    return device_id


# ============================================================
# CONTROLE DE CLIENTES E THREADS
# ============================================================

Clientes = []

lock_clientes = threading.Lock()
lock_threads = threading.Lock()

Threads = set()

encerrando = threading.Event()


def adicionar_cliente(conn):
    with lock_clientes:
        Clientes.append(conn)


def remover_cliente(conn):
    with lock_clientes:
        if conn in Clientes:
            Clientes.remove(conn)


def quantidade_clientes():
    with lock_clientes:
        return len(Clientes)


# ============================================================
# COMUNICACAO JSON
# ============================================================

def enviar_json(conn, mensagem):
    """
    Envia um objeto JSON terminado em quebra de linha.
    """

    payload = (
        json.dumps(mensagem, ensure_ascii=False) + "\n"
    ).encode("utf-8")

    conn.sendall(payload)


# ============================================================
# VALIDACAO DAS MEDICOES
# ============================================================

def validar_resultado(resultado, device_id_autenticado):
    """
    Valida os dados recebidos da BitDogLab.

    Tambem impede que uma placa envie medicoes utilizando
    um device_id diferente daquele autenticado no handshake.
    """

    if not isinstance(resultado, dict):
        raise ValueError(
            "A mensagem JSON precisa ser um objeto."
        )

    if resultado.get("kind") != "measurement":
        raise ValueError(
            "Tipo de mensagem invalido. Esperado: measurement."
        )

    campos_obrigatorios = (
        "device_id",
        "target",
        "type",
        "ok",
        "endpoint"
    )

    ausentes = [
        campo
        for campo in campos_obrigatorios
        if campo not in resultado
    ]

    if ausentes:
        raise ValueError(
            "Campos obrigatorios ausentes: " + ", ".join(ausentes)
        )

    # --------------------------------------------------------
    # DEVICE ID
    # --------------------------------------------------------

    device_id = resultado["device_id"]

    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError(
            "device_id precisa ser um texto nao vazio."
        )

    if device_id != device_id_autenticado:
        raise ValueError(
            "device_id diferente do dispositivo autenticado."
        )

    if len(device_id) > 100:
        raise ValueError("device_id ultrapassa o limite de 100 caracteres.")

    # --------------------------------------------------------
    # TARGET
    # --------------------------------------------------------

    target = resultado["target"]

    if not isinstance(target, str) or not target.strip():
        raise ValueError(
            "target precisa ser um texto nao vazio."
        )

    if len(target) > 100:
        raise ValueError("target ultrapassa 100 caracteres.")

    # --------------------------------------------------------
    # TYPE
    # --------------------------------------------------------

    tipo = resultado["type"]

    if tipo not in TIPOS_PERMITIDOS:
        raise ValueError(
            "Tipo de monitoramento desconhecido: %r" % tipo
        )

    # --------------------------------------------------------
    # ENDPOINT
    # --------------------------------------------------------

    endpoint = resultado["endpoint"]

    if not isinstance(endpoint, str) or not endpoint.strip():
        raise ValueError(
            "endpoint precisa ser um texto nao vazio."
        )

    if len(endpoint) > 255:
        raise ValueError("endpoint ultrapassa 255 caracteres.")

    # --------------------------------------------------------
    # PORT
    # --------------------------------------------------------

    porta = resultado.get("port")

    if porta is not None:

        if isinstance(porta, bool) or not isinstance(porta, int):
            raise ValueError(
                "port precisa ser um numero inteiro."
            )

        if not 1 <= porta <= 65535:
            raise ValueError(
                "port precisa estar entre 1 e 65535."
            )

    # --------------------------------------------------------
    # OK
    # --------------------------------------------------------

    if not isinstance(resultado["ok"], bool):
        raise ValueError(
            "O campo ok precisa ser true ou false."
        )

    # --------------------------------------------------------
    # LATENCIA
    # --------------------------------------------------------

    latencia = resultado.get("latency_ms")

    if latencia is not None:

        if isinstance(latencia, bool) or not isinstance(
            latencia, (int, float)
        ):
            raise ValueError(
                "latency_ms precisa ser numerico."
            )

        if latencia < 0:
            raise ValueError(
                "latency_ms nao pode ser negativo."
            )

    # --------------------------------------------------------
    # CODIGO HTTP
    # --------------------------------------------------------

    codigo = resultado.get("status_code")

    if codigo is not None:

        if isinstance(codigo, bool) or not isinstance(codigo, int):
            raise ValueError(
                "status_code precisa ser inteiro."
            )

    # --------------------------------------------------------
    # MENSAGEM DE ERRO
    # --------------------------------------------------------

    mensagem = resultado.get("error")

    if mensagem is not None and not isinstance(mensagem, str):
        raise ValueError(
            "error precisa ser um texto ou None."
        )

    return resultado


# ============================================================
# PROCESSAMENTO DAS MEDICOES
# ============================================================

def processar_linha(linha, endereco_cliente, device_id_autenticado):
    """
    Processa uma mensagem NDJSON recebida.

    O servidor:
        1. Decodifica o JSON.
        2. Valida os dados.
        3. Encaminha ao repository.
        4. Registra o resultado nos logs.

    Nao executa comandos SQL diretamente.
    """

    linha = linha.strip()

    if not linha:
        return

    if len(linha) > TAMANHO_MAXIMO_MENSAGEM:
        print(
            "[ERRO] Mensagem excedeu o limite:",
            endereco_cliente
        )
        return

    try:

        # 1. Conversao JSON
        resultado = json.loads(linha.decode("utf-8"))

        # 2. Validacao
        validar_resultado(
            resultado,
            device_id_autenticado
        )

        # 3. Persistencia pelo repository
        registro = registrar_medicao(resultado)

        # 4. Log da medicao
        situacao = "OK" if resultado["ok"] else "FALHA"

        print(
            "[DB] %s | %s | %s | Medicao ID: %s" % (
                resultado["device_id"],
                resultado["target"],
                situacao,
                registro["medicao_id"]
            )
        )

        # 5. Log de incidentes
        acao_incidente = registro["acao_incidente"]

        if acao_incidente:

            print(
                "[INCIDENTE] Alvo: %s | Acao: %s | ID: %s" % (
                    resultado["target"],
                    acao_incidente,
                    registro["incidente_id"]
                )
            )

    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as erro:

        print(
            "[ERRO] Mensagem invalida de %s: %s" % (
                endereco_cliente,
                erro
            )
        )

    except SQLAlchemyError as erro:

        print(
            "[DB] Erro ao persistir medicao de %s: %s" % (
                endereco_cliente,
                erro
            )
        )

    except Exception as erro:

        print(
            "[ERRO] Falha inesperada ao processar mensagem de %s: %s" % (
                endereco_cliente,
                erro
            )
        )


# ============================================================
# ATENDIMENTO DOS CLIENTES
# ============================================================

def atender_cliente(conn, endereco):
    """
    Atende uma conexao TCP.

    A primeira mensagem precisa ser um hello valido.
    Depois da autenticacao, o cliente pode enviar medicoes.
    """

    print("[TCP] Cliente conectando:", endereco)

    adicionar_cliente(conn)

    buffer = b""

    autenticado = False
    device_id = None

    prazo_autenticacao = (
        time.monotonic() + TEMPO_LIMITE_AUTENTICACAO_S
    )

    conn.settimeout(TIMEOUT_SOCKET_S)

    try:

        while not encerrando.is_set():

            try:
                bloco = conn.recv(TAMANHO_BUFFER)

            except socket.timeout:

                if (
                    not autenticado
                    and time.monotonic() > prazo_autenticacao
                ):
                    print(
                        "[AUTH] Tempo limite de autenticacao excedido:",
                        endereco
                    )
                    break

                continue

            if not bloco:

                if buffer.strip():
                    print(
                        "[TCP] Linha incompleta descartada de:",
                        endereco
                    )

                break

            buffer += bloco

            # Processa todas as mensagens completas recebidas.
            while b"\n" in buffer:

                linha, buffer = buffer.split(b"\n", 1)

                if len(linha) > TAMANHO_MAXIMO_MENSAGEM:

                    print(
                        "[ERRO] Mensagem excedeu o limite. Cliente:",
                        endereco
                    )

                    return

                # ------------------------------------------------
                # PRIMEIRA MENSAGEM: AUTENTICACAO
                # ------------------------------------------------

                if not autenticado:

                    device_id = autenticar_primeira_mensagem(linha)

                    if device_id is None:

                        print(
                            "[AUTH] Autenticacao recusada para:",
                            endereco
                        )

                        try:
                            enviar_json(
                                conn,
                                {
                                    "kind": "auth",
                                    "ok": False,
                                    "error": "identificacao ou token invalidos"
                                }
                            )

                        except OSError:
                            pass

                        return

                    # Autenticacao aceita.
                    enviar_json(
                        conn,
                        {
                            "kind": "auth",
                            "ok": True
                        }
                    )

                    autenticado = True

                    print(
                        "[AUTH] Dispositivo autenticado: %s (%s)" % (
                            device_id,
                            endereco
                        )
                    )

                # ------------------------------------------------
                # DEMAIS MENSAGENS: MEDICOES
                # ------------------------------------------------

                else:

                    processar_linha(
                        linha,
                        endereco,
                        device_id
                    )

            # Protecao contra buffer excessivo.
            if len(buffer) > TAMANHO_MAXIMO_MENSAGEM:

                print(
                    "[ERRO] Buffer excedeu o limite. "
                    "Encerrando cliente:",
                    endereco
                )

                break

    except (
        ConnectionResetError,
        ConnectionAbortedError,
        OSError
    ) as erro:

        if not encerrando.is_set():
            print(
                "[TCP] Erro com cliente %s: %s" % (
                    endereco,
                    erro
                )
            )

    finally:

        remover_cliente(conn)

        try:
            conn.close()

        except OSError:
            pass

        print("[TCP] Cliente desconectado:", endereco)

        print(
            "[TCP] Clientes conectados:",
            quantidade_clientes()
        )

        with lock_threads:
            Threads.discard(threading.current_thread())


# ============================================================
# ENCERRAMENTO DOS CLIENTES
# ============================================================

def encerrar_clientes():
    """
    Fecha todas as conexoes ativas.

    Isso permite liberar as threads durante o encerramento
    do servidor.
    """

    with lock_clientes:
        conexoes = list(Clientes)

    for conn in conexoes:

        try:
            conn.shutdown(socket.SHUT_RDWR)

        except OSError:
            pass

        try:
            conn.close()

        except OSError:
            pass


# ============================================================
# INICIALIZACAO DO SERVIDOR
# ============================================================

def iniciar_servidor():

    carregar_tokens()

    encerrando.clear()

    servidor = socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM
    )

    servidor.setsockopt(
        socket.SOL_SOCKET,
        socket.SO_REUSEADDR,
        1
    )

    servidor.bind((HOST, PORTA))

    servidor.listen(10)

    servidor.settimeout(TIMEOUT_SOCKET_S)

    print("=" * 52)
    print("           NETSONDA - SERVIDOR TCP")
    print("=" * 52)

    print("Host:", HOST)
    print("Porta:", PORTA)

    print("\nAguardando placas autenticadas...\n")

    try:

        while not encerrando.is_set():

            try:
                conn, endereco = servidor.accept()

            except socket.timeout:
                continue

            except OSError:

                if encerrando.is_set():
                    break

                raise

            thread = threading.Thread(
                target=atender_cliente,
                args=(conn, endereco),
                daemon=True
            )

            with lock_threads:
                Threads.add(thread)

            thread.start()

            print(
                "[TCP] Threads de clientes ativas:",
                threading.active_count() - 1
            )

    except KeyboardInterrupt:

        print(
            "\n[INFO] Ctrl+C recebido. Encerrando servidor..."
        )

    finally:

        encerrando.set()

        try:
            servidor.close()

        except OSError:
            pass

        encerrar_clientes()

        with lock_threads:
            threads_ativas = list(Threads)

        for thread in threads_ativas:
            thread.join(timeout=2)

        print("[INFO] Socket principal fechado.")
        print("[INFO] Servidor NetSonda encerrado.")


# ============================================================
# EXECUCAO
# ============================================================

if __name__ == "__main__":
    iniciar_servidor()
