import os

from flask import Flask
from flask_cors import CORS

from config import Config
from routes.delivery_routes import delivery_bp
from routes.admin_routes import admin_bp
from routes.customer_routes import customer_bp

app = Flask(__name__)
CORS(app, origins=Config.CORS_ORIGINS, supports_credentials=True)

app.register_blueprint(delivery_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(customer_bp)


@app.route("/", methods=["GET"])
def index():
    return {"status": "ok", "service": "maggy-delivery-backend"}


@app.route("/api/health", methods=["GET"])
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5050"))
    app.run(host="0.0.0.0", debug=os.getenv("FLASK_DEBUG") == "1", port=port)
