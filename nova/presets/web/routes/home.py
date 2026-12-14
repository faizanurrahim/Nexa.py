from Nexa import render_template


def register(app):
    @app.get("/")
    def home():
        return render_template("index.nxs", name="{{PROJECT_NAME}}")
