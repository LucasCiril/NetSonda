from flask import Blueprint, jsonify, request

main = Blueprint('main', __name__)

@main.route("/")
def inicio():
    return "<b>Olá, bem vindo."