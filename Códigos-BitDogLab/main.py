# ============================================================
# NetSonda - monitor distribuido de servicos
# Placa: BitDogLab baseada em Raspberry Pi Pico W
# Firmware: MicroPython para Raspberry Pi Pico W
#
# Protocolo TCP: NDJSON (uma mensagem JSON por linha).
# Ao conectar, a placa envia HELLO com device_id e token.
# O servidor precisa responder AUTH com ok=true antes das medicoes.
# A conexao TCP e mantida aberta; se cair, o cliente reconecta.
# Resultados aguardando envio ficam em fila na memoria RAM.
# ============================================================

import time
import socket
import json
import network
import neopixel

from machine import Pin, PWM
import config

try:
    import config_secrets as secrets
except ImportError:
    raise RuntimeError(
        "Crie config_secrets.py na BitDogLab com WIFI_SSID, "
        "WIFI_PASSWORD, SERVER_HOST e DEVICE_TOKEN."
    )


# ----------------------------
# Estado global
# ----------------------------
wlan = network.WLAN(network.STA_IF)

matrix = None
rgb_red = None
rgb_green = None
rgb_blue = None
button_a = None
buzzer = None

# None = ainda nao testado; True = OK; False = falha.
target_states = [None] * len(config.TARGETS)

# Alarme controlado pelo loop principal. A interrupcao do botao apenas
# levanta uma flag, evitando executar operacoes complexas dentro da IRQ.
alarm_active = False
alarm_on_phase = False
alarm_next_toggle = 0
mute_requested = False
button_irq_available = False
last_button_poll = 0

# Cliente TCP do servidor. So recebe um socket depois da autenticacao.
server_socket = None
pending_results = []
server_retry_at = None


# ----------------------------
# Validacao da configuracao
# ----------------------------
def validate_config():
    if len(config.TARGETS) < 4:
        raise ValueError("Configure pelo menos quatro alvos em config.TARGETS")

    if len(config.TARGETS) > config.MATRIX_LED_COUNT:
        raise ValueError("Ha mais alvos do que LEDs disponiveis na matriz 5x5")

    types_found = []
    for target in config.TARGETS:
        target_type = target.get("type")
        if target_type not in ("tcp", "dns", "http"):
            raise ValueError("Tipo de alvo invalido: %s" % target_type)
        if target_type not in types_found:
            types_found.append(target_type)

        if target_type == "tcp":
            if "host" not in target or "port" not in target:
                raise ValueError("Alvo TCP precisa de host e port")
        elif target_type == "dns":
            if "host" not in target:
                raise ValueError("Alvo DNS precisa de host")
        elif target_type == "http":
            if "url" not in target:
                raise ValueError("Alvo HTTP precisa de url")

    if len(types_found) < 2:
        raise ValueError("Configure pelo menos dois tipos diferentes de alvo")

    if config.TEST_INTERVAL_S < 1:
        raise ValueError("TEST_INTERVAL_S deve ser maior que zero")

    # As credenciais ficam em config_secrets.py, que nao deve ser enviado ao Git.
    if not getattr(secrets, "WIFI_SSID", ""):
        raise ValueError("Configure WIFI_SSID em config_secrets.py")
    if not hasattr(secrets, "WIFI_PASSWORD"):
        raise ValueError("Configure WIFI_PASSWORD em config_secrets.py")
    if not getattr(secrets, "SERVER_HOST", ""):
        raise ValueError("Configure SERVER_HOST em config_secrets.py")
    if not getattr(secrets, "DEVICE_TOKEN", ""):
        raise ValueError("Configure DEVICE_TOKEN em config_secrets.py")
    if not getattr(config, "DEVICE_ID", ""):
        raise ValueError("Configure DEVICE_ID em config.py")


# ----------------------------
# Hardware da BitDogLab
# ----------------------------
def init_hardware():
    global matrix, rgb_red, rgb_green, rgb_blue
    global button_a, buzzer, button_irq_available

    matrix = neopixel.NeoPixel(
        Pin(config.MATRIX_PIN, Pin.OUT),
        config.MATRIX_LED_COUNT
    )

    rgb_red = Pin(config.RGB_RED_PIN, Pin.OUT)
    rgb_green = Pin(config.RGB_GREEN_PIN, Pin.OUT)
    rgb_blue = Pin(config.RGB_BLUE_PIN, Pin.OUT)

    button_a = Pin(config.BUTTON_A_PIN, Pin.IN, Pin.PULL_UP)

    buzzer = PWM(Pin(config.BUZZER_PIN))
    buzzer.freq(config.ALARM_FREQUENCY)
    buzzer.duty_u16(0)

    # Estado inicial: LEDs de alvo em azul (aguardando primeiro teste).
    pending_color = matrix_color((0, 0, 120))
    for index in range(config.MATRIX_LED_COUNT):
        matrix[index] = pending_color
    matrix.write()
    set_rgb(0, 0, 1)

    try:
        button_a.irq(trigger=Pin.IRQ_FALLING, handler=button_a_irq)
        button_irq_available = True
    except Exception:
        # Fallback para leitura por polling caso a IRQ nao esteja disponivel.
        button_irq_available = False


def matrix_color(rgb):
    brightness = config.MATRIX_BRIGHTNESS
    return (
        int(rgb[0] * brightness),
        int(rgb[1] * brightness),
        int(rgb[2] * brightness),
    )


def set_rgb(red_on, green_on, blue_on):
    active = 1 if config.RGB_ACTIVE_HIGH else 0
    inactive = 0 if config.RGB_ACTIVE_HIGH else 1

    if rgb_red is not None:
        rgb_red.value(active if red_on else inactive)
        rgb_green.value(active if green_on else inactive)
        rgb_blue.value(active if blue_on else inactive)


def update_target_led(index, state):
    if matrix is None or index >= config.MATRIX_LED_COUNT:
        return

    if state is True:
        color = matrix_color((0, 255, 0))
    elif state is False:
        color = matrix_color((255, 0, 0))
    else:
        color = matrix_color((0, 0, 120))

    matrix[index] = color
    matrix.write()


def update_general_led():
    if any(state is False for state in target_states):
        set_rgb(1, 0, 0)
    elif all(state is True for state in target_states):
        set_rgb(0, 1, 0)
    else:
        set_rgb(0, 0, 1)


# ----------------------------
# Alarme e botao A
# ----------------------------
def button_a_irq(_pin):
    global mute_requested
    mute_requested = True


def start_alarm():
    global alarm_active, alarm_on_phase, alarm_next_toggle

    if buzzer is None or alarm_active:
        return

    alarm_active = True
    alarm_on_phase = True
    buzzer.freq(config.ALARM_FREQUENCY)
    buzzer.duty_u16(30000)
    alarm_next_toggle = time.ticks_add(
        time.ticks_ms(), config.ALARM_ON_MS
    )
    print("[ALARME] Um alvo passou de OK para FALHA. Pressione A para silenciar.")


def stop_alarm():
    global alarm_active, alarm_on_phase
    alarm_active = False
    alarm_on_phase = False
    if buzzer is not None:
        buzzer.duty_u16(0)


def service_alarm():
    global mute_requested, alarm_on_phase, alarm_next_toggle, last_button_poll

    now = time.ticks_ms()
    if not button_irq_available and button_a is not None:
        if button_a.value() == 0 and time.ticks_diff(now, last_button_poll) > 250:
            mute_requested = True
            last_button_poll = now

    if mute_requested:
        mute_requested = False
        if alarm_active:
            stop_alarm()
            print("[ALARME] Silenciado pelo botao A.")

    if not alarm_active or buzzer is None:
        return

    if time.ticks_diff(now, alarm_next_toggle) >= 0:
        alarm_on_phase = not alarm_on_phase
        if alarm_on_phase:
            buzzer.duty_u16(30000)
            duration = config.ALARM_ON_MS
        else:
            buzzer.duty_u16(0)
            duration = config.ALARM_OFF_MS

        alarm_next_toggle = time.ticks_add(now, duration)


# ----------------------------
# Wi-Fi
# ----------------------------
def connect_wifi():
    if wlan.isconnected():
        return True

    print("[WIFI] Conectando a %s..." % secrets.WIFI_SSID)
    try:
        wlan.active(True)
        wlan.connect(secrets.WIFI_SSID, secrets.WIFI_PASSWORD)
    except Exception as exc:
        print("[WIFI] Falha ao iniciar conexao: %s" % str(exc))
        return False

    deadline = time.ticks_add(
        time.ticks_ms(), config.WIFI_CONNECT_TIMEOUT_S * 1000
    )

    while not wlan.isconnected() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
        service_alarm()
        time.sleep_ms(200)

    if wlan.isconnected():
        print("[WIFI] Conectado. IP: %s" % wlan.ifconfig()[0])
        return True

    print("[WIFI] Nao foi possivel conectar. Os testes desta rodada poderao falhar.")
    return False


# ----------------------------
# Funcoes de rede e testes
# ----------------------------
def open_tcp_connection(host, port, timeout_s=None):
    """Resolve host e tenta abrir uma conexao TCP."""
    if timeout_s is None:
        timeout_s = config.SOCKET_TIMEOUT_S

    address_info = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if not address_info:
        raise OSError("getaddrinfo nao retornou enderecos")

    last_error = None
    for info in address_info:
        family, socktype, proto, _canonname, sockaddr = info
        client = socket.socket(family, socktype, proto)
        try:
            client.settimeout(timeout_s)
            client.connect(sockaddr)
            return client
        except Exception as exc:
            last_error = exc
            try:
                client.close()
            except Exception:
                pass

    raise OSError("Falha na conexao TCP: %s" % str(last_error))


def parse_http_url(url):
    """Extrai host, porta e caminho de uma URL http://."""
    if not url.startswith("http://"):
        raise ValueError("Use uma URL http://; HTTPS nao esta habilitado")

    remainder = url[7:]
    slash_index = remainder.find("/")

    if slash_index == -1:
        authority = remainder
        path = "/"
    else:
        authority = remainder[:slash_index]
        path = remainder[slash_index:]

    if not authority:
        raise ValueError("URL HTTP sem host")

    if ":" in authority:
        host, port_text = authority.rsplit(":", 1)
        port = int(port_text)
    else:
        host = authority
        port = 80

    if not host:
        raise ValueError("Host HTTP invalido")

    return host, port, path


def send_all(sock, payload):
    """Envia todos os bytes; socket.send() pode enviar apenas parte."""
    remaining = payload
    while remaining:
        sent = sock.send(remaining)
        if sent is None or sent <= 0:
            raise OSError("Conexao TCP encerrada durante o envio")
        remaining = remaining[sent:]


def recv_line(sock, max_bytes=1024):
    """Recebe uma linha terminada em LF sem consumir bytes da linha seguinte."""
    data = bytearray()

    while len(data) <= max_bytes:
        char = sock.recv(1)
        if not char:
            raise OSError("Servidor encerrou a conexao durante a autenticacao")
        if char == b"\n":
            return bytes(data).decode("utf-8").strip()
        data.extend(char)

    raise OSError("Resposta de autenticacao excedeu o tamanho permitido")


def read_http_status_line(sock):
    data = b""
    while b"\r\n" not in data and len(data) < 256:
        chunk = sock.recv(64)
        if not chunk:
            break
        data += chunk

    if b"\r\n" not in data:
        raise OSError("Resposta HTTP sem linha de status completa")

    status_line = data.split(b"\r\n", 1)[0].decode().strip()
    parts = status_line.split()
    if len(parts) < 2:
        raise OSError("Linha de status HTTP invalida: %s" % status_line)

    return int(parts[1]), status_line


def test_target(target):
    """Executa um alvo e sempre devolve um dicionario de resultado."""
    started = time.ticks_ms()
    target_type = target.get("type")
    result = {
        "kind": "measurement",
        "device_id": config.DEVICE_ID,
        "target": target.get("name", "sem_nome"),
        "type": target_type,
        "endpoint": target.get("url") or target.get("host"),
        "port": target.get("port"),
        "ok": False,
        "latency_ms": None,
        "status_code": None,
        "resolved_ip": None,
        "error": None,
        "uptime_ms": None,
    }

    try:
        if target_type == "tcp":
            client = open_tcp_connection(target["host"], int(target["port"]))
            client.close()
            result["ok"] = True

        elif target_type == "dns":
            addresses = socket.getaddrinfo(target["host"], 0)
            if not addresses:
                raise OSError("Nenhum endereco retornado pelo DNS")
            result["resolved_ip"] = addresses[0][-1][0]
            result["ok"] = True

        elif target_type == "http":
            host, port, path = parse_http_url(target["url"])
            client = open_tcp_connection(host, port)
            try:
                request = (
                    "GET %s HTTP/1.1\r\n"
                    "Host: %s\r\n"
                    "User-Agent: NetSonda/1.0\r\n"
                    "Connection: close\r\n\r\n"
                ) % (path, host)
                send_all(client, request.encode())
                status_code, status_line = read_http_status_line(client)
            finally:
                client.close()

            expected = target.get("expected_status", 200)
            if isinstance(expected, (list, tuple)):
                accepted_codes = expected
            else:
                accepted_codes = (expected,)

            result["status_code"] = status_code
            result["ok"] = status_code in accepted_codes
            if not result["ok"]:
                result["error"] = "Recebido %s; esperado %s" % (
                    status_code, str(accepted_codes)
                )
            result["http_status_line"] = status_line

        else:
            raise ValueError("Tipo de teste desconhecido: %s" % target_type)

    except Exception as exc:
        result["ok"] = False
        result["error"] = str(exc)[:140]

    result["latency_ms"] = time.ticks_diff(time.ticks_ms(), started)
    result["uptime_ms"] = time.ticks_ms()
    return result


# ----------------------------
# Envio TCP ao servidor
# ----------------------------
def close_server_socket():
    global server_socket
    if server_socket is not None:
        try:
            server_socket.close()
        except Exception:
            pass
    server_socket = None


def connect_server(force=False):
    """Abre TCP e autentica a placa antes de liberar o envio de medicoes."""
    global server_socket, server_retry_at

    if server_socket is not None:
        return True

    if not wlan.isconnected():
        return False

    now = time.ticks_ms()
    if (not force and server_retry_at is not None and
            time.ticks_diff(now, server_retry_at) < 0):
        return False

    candidate = None
    try:
        print("[TCP] Conectando ao servidor %s:%s..." % (
            secrets.SERVER_HOST, config.SERVER_PORT
        ))

        candidate = open_tcp_connection(
            secrets.SERVER_HOST,
            int(config.SERVER_PORT),
            config.SOCKET_TIMEOUT_S,
        )

        # Primeira mensagem da conexao: identificacao e token da placa.
        hello = {
            "kind": "hello",
            "device_id": config.DEVICE_ID,
            "token": secrets.DEVICE_TOKEN,
        }
        payload = (json.dumps(hello) + "\n").encode("utf-8")
        send_all(candidate, payload)

        # O servidor responde uma linha JSON. Medicoes so serao enviadas
        # depois de recebermos explicitamente kind=auth e ok=true.
        response_text = recv_line(candidate)
        response = json.loads(response_text)

        if (not isinstance(response, dict) or
                response.get("kind") != "auth" or
                response.get("ok") is not True):
            reason = "resposta de autenticacao invalida"
            if isinstance(response, dict):
                reason = response.get("error", reason)
            raise OSError("Autenticacao recusada: %s" % reason)

        server_socket = candidate
        candidate = None
        server_retry_at = None
        print("[TCP] Placa autenticada pelo servidor.")
        return True

    except Exception as exc:
        if candidate is not None:
            try:
                candidate.close()
            except Exception:
                pass

        server_socket = None
        server_retry_at = time.ticks_add(
            time.ticks_ms(), config.SERVER_RETRY_INTERVAL_S * 1000
        )
        print("[TCP] Servidor indisponivel ou autenticacao falhou: %s" % str(exc))
        return False


def flush_pending_results():
    """Entrega a fila em ordem. Em falha, reconecta e tenta novamente."""
    global server_socket

    if not pending_results:
        return

    if not wlan.isconnected():
        close_server_socket()
        return

    while pending_results:
        if server_socket is None and not connect_server():
            return

        payload = (json.dumps(pending_results[0]) + "\n").encode("utf-8")
        try:
            send_all(server_socket, payload)
            pending_results.pop(0)
            print("[TCP] Resultado enviado. Pendentes: %d" % len(pending_results))

        except Exception as exc:
            print("[TCP] Conexao caiu durante envio: %s" % str(exc))
            close_server_socket()

            # A proxima iteracao reconecta, autentica novamente e reenvia
            # o primeiro item da fila, sem remove-lo antes da confirmacao local.
            if not connect_server(force=True):
                return


def queue_result(result):
    pending_results.append(result)
    flush_pending_results()


# ----------------------------
# Ciclo de monitoramento
# ----------------------------
def run_monitoring_cycle():
    print("\n========== NOVA RODADA DE TESTES ==========")

    for index, target in enumerate(config.TARGETS):
        service_alarm()
        result = test_target(target)
        previous_state = target_states[index]
        current_state = result["ok"]

        target_states[index] = current_state
        update_target_led(index, current_state)
        update_general_led()

        print("[TESTE] %s | %s | %s ms | %s" % (
            result["target"],
            result["type"],
            result["latency_ms"],
            "OK" if current_state else "FALHA",
        ))
        if result.get("error"):
            print("        Erro: %s" % result["error"])
        if result.get("resolved_ip"):
            print("        IP: %s" % result["resolved_ip"])
        if result.get("status_code") is not None:
            print("        HTTP: %s" % result["status_code"])

        # O alarme toca somente na transicao OK -> FALHA.
        # Uma falha ja existente na primeira rodada nao dispara o buzzer.
        if previous_state is True and current_state is False:
            start_alarm()

        queue_result(result)
        service_alarm()

    flush_pending_results()
    print("===========================================")


def main():
    validate_config()
    init_hardware()

    print("NetSonda iniciado.")
    print("Identificacao: %s" % config.DEVICE_ID)
    print("Alvos configurados: %d" % len(config.TARGETS))
    print("Intervalo: %d segundos" % config.TEST_INTERVAL_S)

    connect_wifi()

    while True:
        cycle_started = time.ticks_ms()

        if not wlan.isconnected():
            close_server_socket()
            connect_wifi()

        run_monitoring_cycle()

        # Mantem o intervalo configurado entre inicios de rodada, sem
        # bloquear o botao A nem impedir novas tentativas de envio.
        next_cycle = time.ticks_add(
            cycle_started, config.TEST_INTERVAL_S * 1000
        )
        while time.ticks_diff(next_cycle, time.ticks_ms()) > 0:
            service_alarm()
            flush_pending_results()
            time.sleep_ms(100)


def cleanup():
    close_server_socket()
    stop_alarm()

    if matrix is not None:
        try:
            for index in range(config.MATRIX_LED_COUNT):
                matrix[index] = (0, 0, 0)
            matrix.write()
        except Exception:
            pass

    set_rgb(0, 0, 0)
    if buzzer is not None:
        try:
            buzzer.deinit()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nNetSonda encerrado pelo usuario.")
    finally:
        cleanup()
