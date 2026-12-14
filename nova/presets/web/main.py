from pathlib import Path

from Nexa import NXserver, Response

from routes.home import register as register_home

app = NXserver("{{PROJECT_NAME}}")
register_home(app)


@app.get("/static/<path:filename>")
def static_files(filename):
    root = Path(app.static_dir)
    target = (root / filename).resolve()
    if root not in target.parents or not target.is_file():
        return Response("Not found", status=404)
    return Response.file(target)


if __name__ == "__main__":
    app.run()
