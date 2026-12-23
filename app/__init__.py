# app/__init.py__


from flask import Flask

from app.database import init_db


def create_app():
    # ==========================================
    # CRIAÇÃO DA APLICAÇÃO
    # ==========================================

    app = Flask(__name__,)

    # ==========================================
    # CONFIGURAÇÕES
    # ==========================================

    app.config.from_mapping(
        SECRET_KEY="dev"
    )

    # ==========================================
    # INICIALIZAÇÃO DO BANCO
    # ==========================================

    with app.app_context():
        init_db()

    # ==========================================
    # REGISTRO DAS ROTAS
    # ==========================================

    from app.routes import main

    app.register_blueprint(main)

    return app
