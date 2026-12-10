"""Simulador da BitDogLab em Python (para estudar sem a placa).

Usa o mesmo protocolo do firmware MicroPython: envia leituras ao servidor,
recebe os comandos pendentes, executa-os e confirma o resultado.

Comandos no terminal enquanto o simulador executa:
    quente  - eleva a temperatura simulada acima do limite
    normal  - volta à temperatura normal
    botao   - simula o pressionamento do botão A
    sair    - encerra o simulador
"""
import os
import random
import threading
import time
from dotenv import load_dotenv
import requests

load_dotenv()

SERVIDOR = os.environ.get("SERVIDOR", "http://10.24.7.164:5555")
TOKEN = os.environ.get("TOKEN_DISPOSITIVO", "t0k3n-placa-01")
INTERVALO = float(os.environ.get("INTERVALO", "5"))

ICONES = {"desligado": "⚫", "vermelho": "🔴", "verde": "🟢", "azul": "🔵", "branco": "⚪"}


class BitDogLabSimulada:
    def __init__(self):
        self.temperatura_base = 27.0
        self.botao = False
        self.led = "desligado"
        self.ligada = True

    def ler_temperatura(self):
        return round(self.temperatura_base + random.uniform(-0.5, 0.5), 1)

    def executar(self, comando):
        acao, valor = comando["acao"], comando["valor"]
        if acao == "led" and valor in ICONES:
            self.led = valor
            print(f"   LED RGB: {ICONES[valor]} {valor}")
            return True, "LED " + valor
        if acao == "buzzer" and valor == "bip":
            print("   BUZZER: bip!")
            return True, "bip emitido"
        return False, "comando desconhecido: " + acao


def ciclo(placa, sessao):
    leitura = {"temperatura": placa.ler_temperatura(), "botao": placa.botao, "led": placa.led}
    placa.botao = False  # o botão é "solto" depois de uma leitura
    resposta = sessao.post(f"{SERVIDOR}/api/dispositivo/leituras", json=leitura, timeout=5)
    resposta.raise_for_status()
    print(f"Leitura enviada: {leitura['temperatura']} °C, LED {ICONES[placa.led]}")

    for comando in resposta.json()["comandos"]:
        ok, mensagem = placa.executar(comando)
        sessao.post(f"{SERVIDOR}/api/dispositivo/comandos/{comando['id']}",
                    json={"ok": ok, "mensagem": mensagem, "led": placa.led}, timeout=5)


def ler_teclado(placa):
    while placa.ligada:
        try:
            opcao = input().strip().lower()
        except EOFError:
            return
        if opcao == "quente":
            placa.temperatura_base = 45.0
        elif opcao == "normal":
            placa.temperatura_base = 27.0
        elif opcao == "botao":
            placa.botao = True
        elif opcao == "sair":
            placa.ligada = False


def main():
    placa = BitDogLabSimulada()
    sessao = requests.Session()
    sessao.headers["X-Token"] = TOKEN
    threading.Thread(target=ler_teclado, args=(placa,), daemon=True).start()
    print(f"BitDogLab simulada conectada a {SERVIDOR} (digite quente, normal, botao ou sair)")
    while placa.ligada:
        try:
            ciclo(placa, sessao)
        except requests.exceptions.RequestException as erro:
            print("Falha na comunicação com o servidor:", erro)
        time.sleep(INTERVALO)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nSimulador encerrado.")