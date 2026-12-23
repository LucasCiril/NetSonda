# run.py
# Para funcionamento da aplicação, deve-se rodar este programa.

from app import create_app

# Cria o framework Flask
app = create_app()

# Inicia o programa principal
if __name__ == "__main__":
    app.run(host="0.0.0.0",
            port=5000, 
            debug=True)
