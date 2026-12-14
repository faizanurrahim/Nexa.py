from Nexa import jsonify


def register(app):
    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "{{PROJECT_NAME}}"})

    @app.get("/api/items")
    def items():
        return jsonify(
            {
                "items": [
                    {"id": 1, "name": "first"},
                    {"id": 2, "name": "second"},
                ]
            }
        )
