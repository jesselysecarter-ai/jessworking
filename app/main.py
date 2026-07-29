from fastapi import FastAPI

app = FastAPI(title="Alumni Networking App")


@app.get("/health")
def health():
    return {"status": "ok"}
