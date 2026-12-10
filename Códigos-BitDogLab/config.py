# ============================================================
# NetSonda - configuracoes da BitDogLab
# Edite este arquivo sem precisar alterar o main.py.
# ============================================================

# Wi-Fi da Raspberry Pi Pico W.
WIFI_SSID = "TCM - Cirilo"
WIFI_PASSWORD = "@Perffuturo1"

# Servidor TCP que recebera os resultados.
# Valores preenchidos com base na configuracao usada anteriormente.
SERVER_HOST = "192.168.0.2"
SERVER_PORT = 5555
DEVICE_ID = "bitdoglab-01"

# Intervalo entre o inicio de cada rodada de testes.
TEST_INTERVAL_S = 30

# Timeouts e reconexao.
WIFI_CONNECT_TIMEOUT_S = 15
SOCKET_TIMEOUT_S = 4
SERVER_RETRY_INTERVAL_S = 5

# Pinos da BitDogLab (ajuste conforme a revisao da sua placa).
MATRIX_PIN = 7
MATRIX_LED_COUNT = 25
MATRIX_BRIGHTNESS = 0.10  # Valor entre 0.0 e 1.0

RGB_RED_PIN = 13
RGB_GREEN_PIN = 11
RGB_BLUE_PIN = 12
RGB_ACTIVE_HIGH = True   # LED RGB de catodo comum

BUTTON_A_PIN = 5         # Botao A: silencia o alarme
BUZZER_PIN = 21           # Buzzer A
ALARM_FREQUENCY = 2400
ALARM_ON_MS = 250
ALARM_OFF_MS = 350

# Cada alvo ocupa um LED da matriz, na ordem definida abaixo.
# Tipos aceitos:
#   tcp  -> conecta em host/porta e mede o tempo de conexao
#   dns  -> resolve host usando socket.getaddrinfo()
#   http -> faz GET HTTP e compara o codigo recebido
#
# O teste HTTP desta implementacao aceita URLs http:// (porta 80).
# HTTPS exige configuracao TLS/certificados e nao esta incluido aqui.
TARGETS = [
    {
        "name": "Cloudflare TCP 443",
        "type": "tcp",
        "host": "1.1.1.1",
        "port": 443,
    },
    {
        "name": "Google TCP 443",
        "type": "tcp",
        "host": "8.8.8.8",
        "port": 443,
    },
    {
        "name": "DNS example.com",
        "type": "dns",
        "host": "example.com",
    },
    {
        "name": "HTTP neverssl.com",
        "type": "http",
        "url": "http://neverssl.com/",
        "expected_status": 200,
    },
]
