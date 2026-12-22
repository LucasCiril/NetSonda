
import os
import time
import logging
import requests

from datetime import datetime
from dotenv import load_dotenv

# =====================================================
# CONFIGURAÇÕES
# =====================================================

load_dotenv()

TOKEN = os.getenv("TELEGRAM_TOKEN")
API_URL = os.getenv("API_URL", "http://127.0.0.1:5000").rstrip("/")

AUTHORIZED_CHAT_IDS = {
    int(chat_id.strip())
    for chat_id in os.getenv("AUTHORIZED_CHAT_IDS", "").split(",")
    if chat_id.strip().isdigit()
}

INTERVALO = int(os.getenv("INTERVALO_MONITORAMENTO", "10"))

TELEGRAM_URL = f"https://api.telegram.org/bot{TOKEN}"

offset = 0
estados_anteriores = {}

logging.basicConfig(
    filename="bot.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

# =====================================================
# COMUNICAÇÃO COM TELEGRAM
# =====================================================

def enviar_mensagem(chat_id, mensagem):
    try:
        requests.post(
            f"{TELEGRAM_URL}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": mensagem
            },
            timeout=15
        ).raise_for_status()

    except requests.RequestException as erro:
        logging.error(f"Erro ao enviar mensagem: {erro}")


def receber_mensagens():
    global offset

    try:
        resposta = requests.get(
            f"{TELEGRAM_URL}/getUpdates",
            params={
                "offset": offset,
                "timeout": 25
            },
            timeout=35
        )

        resposta.raise_for_status()

        dados = resposta.json()

        if not dados.get("ok"):
            return []

        mensagens = dados.get("result", [])

        for mensagem in mensagens:
            offset = mensagem["update_id"] + 1

        return mensagens

    except requests.RequestException as erro:
        logging.error(f"Erro ao receber mensagens: {erro}")
        return []


# =====================================================
# COMUNICAÇÃO COM A API REST
# =====================================================

def consultar_api(endpoint, params=None):
    try:
        resposta = requests.get(
            f"{API_URL}{endpoint}",
            params=params,
            timeout=10
        )

        resposta.raise_for_status()

        return resposta.json()

    except requests.RequestException as erro:
        logging.error(f"Erro na API {endpoint}: {erro}")
        return None


def registrar_comando(chat_id, comando, autorizado=True):
    """
    Registra o comando na API para armazenamento no SQLite.

    Requer a implementação de POST /api/comandos no servidor.
    """

    try:
        requests.post(
            f"{API_URL}/api/comandos",
            json={
                "chat_id": chat_id,
                "comando": comando,
                "autorizado": autorizado,
                "horario": datetime.now().isoformat()
            },
            timeout=5
        ).raise_for_status()

    except requests.RequestException as erro:
        logging.warning(f"Não foi possível registrar comando na API: {erro}")


# =====================================================
# FUNÇÕES AUXILIARES
# =====================================================

def obter_lista(dados, chave):
    """
    Aceita tanto uma lista JSON direta quanto um objeto
    contendo a lista na chave informada.
    """

    if isinstance(dados, list):
        return dados

    if isinstance(dados, dict):
        return dados.get(chave, [])

    return []


def nome_alvo(alvo):
    return alvo.get("nome", alvo.get("name", "Alvo desconhecido"))


def alvo_online(alvo):
    """
    Aceita status como 'ok', 'online', 'up' ou booleano.
    """

    status = alvo.get("status", alvo.get("online", False))

    if isinstance(status, bool):
        return status

    return str(status).lower() in ("ok", "online", "up", "true")


def formatar_status(alvo):
    nome = nome_alvo(alvo)

    status = "🟢 ONLINE" if alvo_online(alvo) else "🔴 OFFLINE"

    latencia = alvo.get("latencia_ms", alvo.get("latencia"))

    tipo = alvo.get("tipo", "Não informado")
    sonda = alvo.get("sonda", alvo.get("sonda_id", "Não informada"))

    texto = (
        f"Alvo: {nome}\n"
        f"Tipo: {tipo}\n"
        f"Estado: {status}\n"
        f"Sonda: {sonda}"
    )

    if latencia is not None:
        texto += f"\nLatência: {latencia} ms"

    return texto


# =====================================================
# COMANDO /START
# =====================================================

def comando_start(chat_id):
    mensagem = (
        "🌐 NETSONDA - Monitoramento de Rede\n\n"
        "Bem-vindo ao sistema de monitoramento!\n\n"
        "Comandos disponíveis:\n\n"
        "/status - Estado atual dos serviços\n"
        "/historico - Histórico de incidentes\n"
        "/historico nome - Histórico de um alvo\n"
        "/disponibilidade N - Disponibilidade em N dias\n"
        "/sondas - Placas conectadas\n\n"
        "O sistema também enviará alertas automáticos "
        "quando detectar quedas e retornos."
    )

    enviar_mensagem(chat_id, mensagem)


# =====================================================
# COMANDO /STATUS
# =====================================================

def comando_status(chat_id):
    dados = consultar_api("/api/status")

    if dados is None:
        enviar_mensagem(
            chat_id,
            "❌ Não foi possível consultar o servidor."
        )
        return

    alvos = obter_lista(dados, "alvos")

    if not alvos:
        enviar_mensagem(chat_id, "Nenhum alvo encontrado.")
        return

    mensagem = "📊 STATUS DOS SERVIÇOS\n\n"

    for alvo in alvos:
        mensagem += formatar_status(alvo)
        mensagem += "\n\n"

    enviar_mensagem(chat_id, mensagem)


# =====================================================
# COMANDO /HISTORICO
# =====================================================

def comando_historico(chat_id, nome=None):

    parametros = {}

    if nome:
        parametros["alvo"] = nome

    dados = consultar_api(
        "/api/incidentes",
        params=parametros
    )

    if dados is None:
        enviar_mensagem(
            chat_id,
            "❌ Erro ao consultar o histórico."
        )
        return

    incidentes = obter_lista(dados, "incidentes")

    if not incidentes:
        enviar_mensagem(
            chat_id,
            "Nenhum incidente encontrado."
        )
        return

    mensagem = "📜 HISTÓRICO DE INCIDENTES\n\n"

    for incidente in incidentes[:15]:

        alvo = incidente.get(
            "alvo",
            incidente.get("nome_alvo", "Desconhecido")
        )

        inicio = incidente.get(
            "inicio",
            incidente.get("inicio_em", "Não informado")
        )

        fim = incidente.get(
            "fim",
            incidente.get("fim_em", "Ainda em andamento")
        )

        duracao = incidente.get(
            "duracao",
            incidente.get("duracao_segundos", "Não informada")
        )

        mensagem += (
            f"🔴 Alvo: {alvo}\n"
            f"Início: {inicio}\n"
            f"Fim: {fim}\n"
            f"Duração: {duracao}\n\n"
        )

    enviar_mensagem(chat_id, mensagem)


# =====================================================
# COMANDO /DISPONIBILIDADE
# =====================================================

def comando_disponibilidade(chat_id, dias):

    dados = consultar_api(
        "/api/disponibilidade",
        params={"dias": dias}
    )

    if dados is None:
        enviar_mensagem(
            chat_id,
            "❌ Não foi possível consultar a disponibilidade."
        )
        return

    alvos = obter_lista(dados, "alvos")

    if not alvos:
        enviar_mensagem(
            chat_id,
            "Nenhum dado de disponibilidade encontrado."
        )
        return

    mensagem = (
        f"📈 DISPONIBILIDADE DOS ÚLTIMOS {dias} DIAS\n\n"
    )

    for alvo in alvos:

        nome = nome_alvo(alvo)

        percentual = alvo.get(
            "disponibilidade",
            alvo.get("percentual", "Não informado")
        )

        mensagem += (
            f"🌐 {nome}\n"
            f"Disponibilidade: {percentual}%\n\n"
        )

    enviar_mensagem(chat_id, mensagem)


# =====================================================
# COMANDO /SONDAS
# =====================================================

def comando_sondas(chat_id):

    dados = consultar_api("/api/sondas")

    if dados is None:
        enviar_mensagem(
            chat_id,
            "❌ Não foi possível consultar as sondas."
        )
        return

    sondas = obter_lista(dados, "sondas")

    if not sondas:
        enviar_mensagem(
            chat_id,
            "Nenhuma sonda encontrada."
        )
        return

    mensagem = "📡 SONDAS DO NETSONDA\n\n"

    for sonda in sondas:

        nome = sonda.get(
            "nome",
            sonda.get("id", "Desconhecida")
        )

        estado = sonda.get(
            "status",
            "Não informado"
        )

        ip = sonda.get("ip", "Não informado")

        mensagem += (
            f"📍 {nome}\n"
            f"Estado: {estado}\n"
            f"IP: {ip}\n\n"
        )

    enviar_mensagem(chat_id, mensagem)


# =====================================================
# PROCESSAMENTO DOS COMANDOS
# =====================================================

def processar_comando(chat_id, texto):

    partes = texto.strip().split()

    if not partes:
        return

    comando = partes[0].lower().split("@")[0]

    argumentos = partes[1:]

    registrar_comando(chat_id, texto)

    logging.info(
        f"Comando recebido: {texto} | Chat: {chat_id}"
    )

    if comando == "/start":
        comando_start(chat_id)

    elif comando == "/status":
        comando_status(chat_id)

    elif comando == "/historico":

        nome = " ".join(argumentos) if argumentos else None

        comando_historico(chat_id, nome)

    elif comando == "/disponibilidade":

        if not argumentos:
            enviar_mensagem(
                chat_id,
                "Utilize: /disponibilidade 7"
            )
            return

        try:
            dias = int(argumentos[0])

            if dias < 1:
                raise ValueError

            comando_disponibilidade(chat_id, dias)

        except ValueError:
            enviar_mensagem(
                chat_id,
                "Informe um número válido de dias."
            )

    elif comando == "/sondas":
        comando_sondas(chat_id)

    else:
        enviar_mensagem(
            chat_id,
            "Comando desconhecido. Utilize /start."
        )


# =====================================================
# RECEBIMENTO E AUTORIZAÇÃO
# =====================================================

def verificar_mensagens():

    mensagens = receber_mensagens()

    for update in mensagens:

        mensagem = update.get("message")

        if not mensagem:
            continue

        chat_id = mensagem["chat"]["id"]

        texto = mensagem.get("text", "")

        if not texto.startswith("/"):
            continue

        if chat_id not in AUTHORIZED_CHAT_IDS:

            logging.warning(
                f"Acesso não autorizado: {chat_id} | {texto}"
            )

            registrar_comando(
                chat_id,
                texto,
                autorizado=False
            )

            continue

        processar_comando(chat_id, texto)


# =====================================================
# MONITORAMENTO AUTOMÁTICO
# =====================================================

def monitorar_servicos():

    global estados_anteriores

    dados = consultar_api("/api/status")

    if dados is None:
        return

    alvos = obter_lista(dados, "alvos")

    for alvo in alvos:

        nome = nome_alvo(alvo)

        atual = alvo_online(alvo)

        # Primeira consulta: estabelece o estado inicial.
        if nome not in estados_anteriores:
            estados_anteriores[nome] = atual
            continue

        anterior = estados_anteriores[nome]

        # Transição ONLINE -> OFFLINE
        if anterior and not atual:

            sonda = alvo.get(
                "sonda",
                alvo.get("sonda_id", "Desconhecida")
            )

            mensagem = (
                "🚨 ALERTA DE QUEDA - NETSONDA\n\n"
                f"Serviço: {nome}\n"
                f"Sonda: {sonda}\n"
                f"Estado: OFFLINE\n"
                f"Detectado em: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}"
            )

            enviar_para_administradores(mensagem)

            logging.warning(f"Serviço caiu: {nome}")

        # Transição OFFLINE -> ONLINE
        elif not anterior and atual:

            mensagem = (
                "✅ SERVIÇO RESTABELECIDO - NETSONDA\n\n"
                f"Serviço: {nome}\n"
                f"Estado: ONLINE\n"
                f"Restabelecido em: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}"
            )

            enviar_para_administradores(mensagem)

            logging.info(f"Serviço voltou: {nome}")

        estados_anteriores[nome] = atual


def enviar_para_administradores(mensagem):

    for chat_id in AUTHORIZED_CHAT_IDS:
        enviar_mensagem(chat_id, mensagem)


# =====================================================
# EXECUÇÃO PRINCIPAL
# =====================================================

def main():

    if not TOKEN:
        raise ValueError(
            "Configure TELEGRAM_TOKEN no arquivo .env"
        )

    if not AUTHORIZED_CHAT_IDS:
        raise ValueError(
            "Configure pelo menos um chat_id autorizado."
        )

    print("=" * 45)
    print("       NETSONDA - BOT TELEGRAM")
    print("=" * 45)
    print("Bot iniciado com sucesso!")
    print(f"API: {API_URL}")
    print(f"Administradores: {len(AUTHORIZED_CHAT_IDS)}")
    print(f"Monitoramento: {INTERVALO} segundos")
    print("=" * 45)

    ultimo_monitoramento = 0

    while True:

        try:
            # Recebe comandos do Telegram
            verificar_mensagens()

            # Monitora os serviços
            agora = time.monotonic()

            if agora - ultimo_monitoramento >= INTERVALO:

                monitorar_servicos()

                ultimo_monitoramento = agora

        except KeyboardInterrupt:
            print("\nBot encerrado.")
            break

        except Exception as erro:

            logging.exception(
                f"Erro inesperado: {erro}"
            )

            time.sleep(2)


if __name__ == "__main__":
    main()
