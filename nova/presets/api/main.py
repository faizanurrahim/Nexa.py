from Nexa import NXserver, jsonify

from routes.api import register as register_api

app = NXserver("{{PROJECT_NAME}}")
register_api(app)


@app.get("/")
def index():
    return jsonify({"service": "{{PROJECT_NAME}}", "docs": "/api/health"})


if __name__ == "__main__":
    app.run()
