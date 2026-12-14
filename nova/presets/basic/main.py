from Nexa import NXserver

app = NXserver("{{PROJECT_NAME}}")


@app.get("/")
def home():
    return "Hello from {{PROJECT_NAME}}!"


if __name__ == "__main__":
    app.run()
