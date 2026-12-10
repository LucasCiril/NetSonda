# app/__init.py__

from flask import Flask

# Criação do framework flask
def create_app():
    app = Flask(__name__)

    # Caminho das configurações da aplicação    
    #app.config.from_object("config.Config")

    # Permissão para que acentos possam ser lidos em respostas JSON
    app.json.ensure_ascii = False

    # Permissão negada para que os JSON venham em ordem alfabética (À sua escolha)
    app.json.sort_keys = False

    return app