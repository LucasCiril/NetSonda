import json
import re
import socket
import threading
from datetime import datetime
from pathlib import Path

# ============================================================
# NetSonda - servidor TCP para receber resultados da BitDogLab
# Protocolo: NDJSON (um objeto JSON por linha, terminado em '\n')
# Cada mensagem recebida e armazenada em um arquivo .json separado.
# ============================================================

# ----------------------
# CONFIGURACAO
# ----------------------
HOST = "0.0.0.0"
PORTA = 5555

# Os arquivos serao gravados em uma pasta ao lado deste script.
PASTA_DADOS = Path(__file__).resolve().parent / "dados_netsonda"

TAMANHO_BUFFER = 4096
TAMANHO_MAXIMO_MENSAGEM = 128 * 1024  # 128 KiB por mensagem JSON
TIMEOUT_SOCKET_S = 1.0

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


def validar_resultado(resultado):
    """Valida a estrutura basica enviada pelo main.py da BitDogLab."""
    if not isinstance(resultado, dict):
        raise ValueError("A mensagem JSON precisa ser um objeto.")

    campos_obrigatorios = ("device_id", "target", "type", "ok")
    ausentes = [campo for campo in campos_obrigatorios if campo not in resultado]
    if ausentes:
        raise ValueError("Campos obrigatorios ausentes: " + ", ".join(ausentes))

    if resultado["type"] not in ("tcp", "dns", "http"):
        raise ValueError("Tipo de teste desconhecido: %r" % resultado["type"])

    if not isinstance(resultado["ok"], bool):
        raise ValueError("O campo 'ok' precisa ser true ou false.")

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

        # Preserva os campos enviados pela placa e acrescenta metadados do servidor.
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

            # A troca atomica evita deixar um JSON parcialmente escrito.
            caminho_temporario.replace(caminho_final)
        except Exception:
            try:
                caminho_temporario.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    return caminho_final


def processar_linha(linha, endereco_cliente):
    """Converte uma linha NDJSON e salva o resultado recebido."""
    linha = linha.strip()
    if not linha:
        return

    if len(linha) > TAMANHO_MAXIMO_MENSAGEM:
        print("[ERRO] Mensagem excedeu o limite de tamanho:", endereco_cliente)
        return

    try:
        resultado = json.loads(linha.decode("utf-8"))
        validar_resultado(resultado)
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
        print("[ERRO] JSON invalido de %s: %s" % (endereco_cliente, erro))
    except OSError as erro:
        print("[ERRO] Nao foi possivel salvar o JSON recebido: %s" % erro)


def atender_cliente(conn, endereco):
    """Mantem a conexao aberta e processa varias mensagens JSON por cliente."""
    print("[TCP] Cliente conectado:", endereco)
    adicionar_cliente(conn)

    buffer = b""
    conn.settimeout(TIMEOUT_SOCKET_S)

    try:
        while not encerrando.is_set():
            try:
                bloco = conn.recv(TAMANHO_BUFFER)
            except socket.timeout:
                continue

            if not bloco:
                # Processa eventual ultima mensagem sem '\\n' antes do EOF.
                if buffer.strip():
                    processar_linha(buffer, endereco)
                break

            buffer += bloco

            # Uma conexao pode trazer varias mensagens no mesmo recv().
            while b"\n" in buffer:
                linha, buffer = buffer.split(b"\n", 1)
                processar_linha(linha, endereco)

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
    print("Aguardando placas BitDogLab...\n")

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

        # Aguarda brevemente as threads terminarem de limpar seus sockets.
        with lock_threads:
            threads_ativas = list(Threads)
        for thread in threads_ativas:
            thread.join(timeout=2)

        print("[INFO] Socket principal fechado.")
        print("[INFO] Servidor NetSonda encerrado.")


if __name__ == "__main__":
    iniciar_servidor()
