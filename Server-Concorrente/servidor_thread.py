import socket
import threading

#======================
# CONFIGURAÇÃO
#======================

HOST = '0.0.0.0'
PORTA = 5555
Clientes = []
lock = threading.Lock()

#==========================
# CONTROLE DE CLIENTES
#==========================

def adicionar_cliente(conn):

    with lock:
        Clientes.append(conn)

def remover_cliente(conn):

    with lock:
        if conn in Clientes:
            Clientes.remove(conn)

def quantidade_clientes():

    with lock:
        return len(Clientes)

#======================
# MENU PRINCIPAL
#======================

def menu():
    return """
========================================
             MENU
========================================
1 - Classificacao da Formula 1

4 - Sair
Escolha uma opcao:
"""

#========================
# ATENDER CLIENTE
#========================

def atender_cliente(conn, endereco):
    print('Cliente conectado!', endereco)
    adicionar_cliente(conn)

    try:
        mensagem = 'Bem vindo ao Servidor!\n' + menu()
        conn.sendall(
            mensagem
            .encode()
        )

    except Exception as erro:

        print(
            'Erro com cliente',
            endereco,
            ':',
            erro
        )

    finally:

        remover_cliente(conn)

        conn.close()

        print(
            'Cliente desconectado:',
              endereco)

servidor = socket.socket(
    socket.AF_INET,
    socket.SOCK_STREAM
)

servidor.setsockopt(
    socket.SOL_SOCKET,
    socket.SO_REUSEADDR,
    1
)
servidor.bind(
    (HOST,PORTA)
)

servidor.listen(10)

print("========================================")
print("       SERVIDOR TCP INICIADO")
print("========================================")
print("Porta:", PORTA)
print("Aguardando clientes...")
print()

#==========================
# ACEITANDO CLIENTES
#==========================

while True:

    conn, endereco = servidor.accept()
    thread = threading.Thread(
        target=atender_cliente,
        args=(conn, endereco)
    )
    thread.start()

    print(
        'Threads ativas',
        threading.active_count() -1
        )