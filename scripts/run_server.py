"""以 .env 內的 PORT/RELOAD 啟動 uvicorn，避免 shell 預設值先展開。"""
import uvicorn

from app.config import PORT, RELOAD


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=PORT, reload=RELOAD)
