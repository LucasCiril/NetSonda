import hmac
import json
import os
import re
import socket
import threading
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# ============================================================
# NetSonda - servidor TCP para receber resultados da BitDogLab
# Protocolo: NDJSON (um objeto JSON por linha, terminado em '\n')
# Primeira mensagem: hello com device_id e token.
# Resposta do servidor: auth com ok=true/false.
# Depois da autenticacao, recebe mensagens measurement.
# Nesta versao, as medicoes continuam sendo armazenadas em JSON.
# A migracao para SQLite pode ser feita em uma etapa posterior.
# ============================================================

# ----------------------
# CONFIGURACAO
# ----------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

HOST = "0.0.0.0"
PORTA = 5555

# Os arquivos serao gravados em uma pasta ao lado deste script.
PASTA_DADOS = Path(__file__).resolve().parent / "dados_netsonda"

TAMANHO_BUFFER = 4096
TAMANHO_MAXIMO_MENSAGEM = 128 * 1024  # 128 KiB por mensagem JSON
TIMEOUT_SOCKET_S = 1.0

# Preenchido por carregar_tokens() antes de iniciar o socket servidor.
TOKENS_DISPOSITIVOS = {}

# ----------------------
# CONTROLE GLOBAL
# ----------------------
Clientes = []
lock_clientes = threading.Lock()
lock_arquivos = threading.Lock()
lock_threads = threading.Lock()
Threads = set()
encerrando = threading.Event()
contador_arquivos = 0


def carregar_tokens():
    """Carrega o mapa device_id -> token a partir do arquivo .env."""
    global TOKENS_DISPOSITIVOS

    texto = os.environ.get("DEVICE_TOKENS_JSON", "").strip()
    if not texto:
        raise RuntimeError(
            "DEVICE_TOKENS_JSON nao foi definido no .env. "
            "Exemplo: {\"bitdoglab-01\":\"TOKEN_FORTE\"}"
        )

    try:
        dados = json.loads(texto)
    except json.JSONDecodeError as erro:
        raise RuntimeError("DEVICE_TOKENS_JSON nao contem JSON valido: %s" % erro)

    if not isinstance(dados, dict) or not dados:
        raise RuntimeError("DEVICE_TOKENS_JSON deve ser um objeto JSON nao vazio")

    tokens = {}
    for device_id, token in dados.items():
        if not isinstance(device_id, str) or not device_id.strip():
            raise RuntimeError("Existe um device_id invalido em DEVICE_TOKENS_JSON")
        if not isinstance(token, str) or not token.strip():
            raise RuntimeError("Existe um token vazio para o dispositivo %s" % device_id)
        tokens[device_id] = token

    TOKENS_DISPOSITIVOS = tokens
    print("[AUTH] Dispositivos autorizados:", ", ".join(sorted(tokens.keys())))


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


def nome_seguro(valor, limite=48):
    """Remove caracteres que nao devem aparecer em nomes de arquivos."""
    texto = str(valor or "sem_identificacao")
    texto = re.sub(r"[^A-Za-z0-9._-]+", "_", texto)
    texto = texto.strip("._-")
    return (texto or "sem_identificacao")[:limite]


def enviar_json(conn, mensagem):
    payload = (json.dumps(mensagem, ensure_ascii=False) + "\n").encode("utf-8")
    conn.sendall(payload)


def autenticar_primeira_mensagem(linha):
    """Valida o hello inicial. Retorna device_id em caso de sucesso."""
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

    if not isinstance(device_id, str) or not isinstance(token_recebido, str):
        return None

    token_esperado = TOKENS_DISPOSITIVOS.get(device_id)
    if token_esperado is None:
        return None

    # Compara sem revelar o token em logs ou mensagens de erro.
    if not hmac.compare_digest(token_recebido, token_esperado):
        return None

    return device_id


def validar_resultado(resultado, device_id_autenticado):
    """Valida a medicao e impede que a placa altere o device_id autenticado."""
    if not isinstance(resultado, dict):
        raise ValueError("A mensagem JSON precisa ser um objeto.")

    if resultado.get("kind") != "measurement":
        raise ValueError("Tipo de mensagem invalido; esperado measurement.")

    campos_obrigatorios = ("device_id", "target", "type", "ok")
    ausentes = [campo for campo in campos_obrigatorios if campo not in resultado]
    if ausentes:
        raise ValueError("Campos obrigatorios ausentes: " + ", ".join(ausentes))

    if resultado["device_id"] != device_id_autenticado:
        raise ValueError("device_id da medicao difere do dispositivo autenticado.")

    if resultado["type"] not in ("tcp", "dns", "http"):
        raise ValueError("Tipo de teste desconhecido: %r" % resultado["type"])

    if not isinstance(resultado["ok"], bool):
        raise ValueError("O campo 'ok' precisa ser true ou false.")

    if not isinstance(resultado["target"], str) or not resultado["target"].strip():
        raise ValueError("O campo 'target' precisa ser um texto nao vazio.")

    return resultado


def salvar_resultado(resultado, endereco_cliente):
    """Salva uma mensagem em arquivo JSON unico, sem sobrescrever anteriores."""
    global contador_arquivos

    agora = datetime.now().astimezone()
    data_pasta = agora.strftime("%Y-%m-%d")
    horario_arquivo = agora.strftime("%Y%m%d_%H%M%S_%f")

    dispositivo = nome_seguro(resultado.get("device_id"))
    alvo = nome_seguro(resultado.get("target"))

    # O lock evita colisao entre threads que recebam mensagens simultaneamente.
    with lock_arquivos:
        contador_arquivos += 1
        sequencia = contador_arquivos

        pasta_destino = PASTA_DADOS / data_pasta / dispositivo
        pasta_destino.mkdir(parents=True, exist_ok=True)

        nome_arquivo = "%s_%s_%s_%06d.json" % (
            dispositivo,
            alvo,
            horario_arquivo,
            sequencia,
        )
        caminho_final = pasta_destino / nome_arquivo
        caminho_temporario = caminho_final.with_suffix(".json.tmp")

        registro = dict(resultado)
        registro["_server"] = {
            "received_at": agora.isoformat(timespec="milliseconds"),
            "client_ip": endereco_cliente[0],
            "client_port": endereco_cliente[1],
        }

        try:
            with caminho_temporario.open("w", encoding="utf-8") as arquivo:
                json.dump(registro, arquivo, ensure_ascii=False, indent=4)
                arquivo.write("\n")

            caminho_temporario.replace(caminho_final)
        except Exception:
            try:
                caminho_temporario.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    return caminho_final


def processar_linha(linha, endereco_cliente, device_id_autenticado):
    """Converte uma linha NDJSON, valida a origem e salva o resultado."""
    linha = linha.strip()
    if not linha:
        return

    if len(linha) > TAMANHO_MAXIMO_MENSAGEM:
        print("[ERRO] Mensagem excedeu o limite de tamanho:", endereco_cliente)
        return

    try:
        resultado = json.loads(linha.decode("utf-8"))
        validar_resultado(resultado, device_id_autenticado)
        caminho = salvar_resultado(resultado, endereco_cliente)

        situacao = "OK" if resultado["ok"] else "FALHA"
        print(
            "[JSON] %s | %s | %s | salvo em: %s" % (
                resultado["device_id"],
                resultado["target"],
                situacao,
                caminho,
            )
        )

    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as erro:
        print("[ERRO] Mensagem invalida de %s: %s" % (endereco_cliente, erro))
    except OSError as erro:
        print("[ERRO] Nao foi possivel salvar o resultado recebido: %s" % erro)


def atender_cliente(conn, endereco):
    """Atende um cliente, autentica sua primeira mensagem e recebe medicoes."""
    print("[TCP] Cliente conectando:", endereco)
    adicionar_cliente(conn)

    buffer = b""
    autenticado = False
    device_id = None
    conn.settimeout(TIMEOUT_SOCKET_S)
    prazo_autenticacao = datetime.now().timestamp() + 10

    try:
        while not encerrando.is_set():
            try:
                bloco = conn.recv(TAMANHO_BUFFER)
            except socket.timeout:
                if not autenticado and datetime.now().timestamp() > prazo_autenticacao:
                    print("[AUTH] Tempo limite de autenticacao excedido:", endereco)
                    break
                continue

            if not bloco:
                if buffer.strip():
                    print("[TCP] Linha incompleta descartada de:", endereco)
                break

            buffer += bloco

            while b"\n" in buffer:
                linha, buffer = buffer.split(b"\n", 1)
                if len(linha) > TAMANHO_MAXIMO_MENSAGEM:
                    print("[ERRO] Mensagem excedeu o limite. Cliente:", endereco)
                    return

                if not autenticado:
                    device_id = autenticar_primeira_mensagem(linha)
                    if device_id is None:
                        print("[AUTH] Autenticacao recusada para:", endereco)
                        try:
                            enviar_json(conn, {
                                "kind": "auth",
                                "ok": False,
                                "error": "identificacao ou token invalidos",
                            })
                        except OSError:
                            pass
                        return

                    enviar_json(conn, {"kind": "auth", "ok": True})
                    autenticado = True
                    print("[AUTH] Dispositivo autenticado: %s (%s)" % (
                        device_id, endereco
                    ))
                else:
                    processar_linha(linha, endereco, device_id)

            if len(buffer) > TAMANHO_MAXIMO_MENSAGEM:
                print("[ERRO] Buffer excedeu o limite. Encerrando cliente:", endereco)
                break

    except (ConnectionResetError, ConnectionAbortedError, OSError) as erro:
        if not encerrando.is_set():
            print("[TCP] Erro com cliente %s: %s" % (endereco, erro))

    finally:
        remover_cliente(conn)
        try:
            conn.close()
        except OSError:
            pass

        print("[TCP] Cliente desconectado:", endereco)
        print("[TCP] Clientes conectados:", quantidade_clientes())

        with lock_threads:
            Threads.discard(threading.current_thread())


def encerrar_clientes():
    """Fecha as conexoes ativas para liberar as threads no encerramento."""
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


def iniciar_servidor():
    carregar_tokens()
    PASTA_DADOS.mkdir(parents=True, exist_ok=True)

    servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    servidor.bind((HOST, PORTA))
    servidor.listen(10)
    servidor.settimeout(TIMEOUT_SOCKET_S)

    print("=" * 52)
    print("           NETSONDA - SERVIDOR TCP")
    print("=" * 52)
    print("Host:", HOST)
    print("Porta:", PORTA)
    print("Pasta de dados:", PASTA_DADOS)
    print("Aguardando placas autenticadas...\n")

    try:
        while not encerrando.is_set():
            try:
                conn, endereco = servidor.accept()
            except socket.timeout:
                continue

            thread = threading.Thread(
                target=atender_cliente,
                args=(conn, endereco),
                daemon=True,
            )

            with lock_threads:
                Threads.add(thread)
            thread.start()

            print("[TCP] Threads de clientes ativas:", threading.active_count() - 1)

    except KeyboardInterrupt:
        print("\n[INFO] Interrupcao recebida (Ctrl+C). Encerrando servidor...")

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


if __name__ == "__main__":
    iniciar_servidor()
