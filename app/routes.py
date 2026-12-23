# app/routes.py
from flask import Blueprint, jsonify, request

from app import repository

main = Blueprint("main", __name__)


@main.get("/")
def inicio():
    return jsonify(
        projeto="NetSonda",
        rotas=[
            "/api/status",
            "/api/incidentes",
            "/api/disponibilidade?dias=7",
            "/api/sondas",
        ],
    )


@main.get("/api/status")
def status():
    return jsonify(alvos=repository.listar_status())


@main.get("/api/incidentes")
def incidentes():
    nome = request.args.get("alvo")
    return jsonify(incidentes=repository.listar_incidentes(nome))


@main.get("/api/disponibilidade")
def disponibilidade():
    try:
        dias = int(request.args.get("dias", "1"))
    except ValueError:
        dias = 0
    if not 1 <= dias <= 365:
        return jsonify(erro="'dias' deve ser um inteiro entre 1 e 365"), 400

    return jsonify(dias=dias, alvos=repository.calcular_disponibilidade(dias))


@main.get("/api/sondas")
def sondas():
    return jsonify(sondas=repository.listar_sondas())


@main.post("/api/comandos")
def comandos():
    dados = request.get_json(silent=True)
    if (
        not isinstance(dados, dict)
        or type(dados.get("chat_id")) is not int
        or not isinstance(dados.get("comando"), str)
        or not isinstance(dados.get("autorizado"), bool)
    ):
        return jsonify(erro="Envie chat_id, comando e autorizado"), 400

    repository.registrar_comando(dados["chat_id"], dados["comando"], dados["autorizado"])
    return jsonify(ok=True), 201
