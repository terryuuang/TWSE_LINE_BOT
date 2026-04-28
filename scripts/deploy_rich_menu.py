"""建立並上傳自訂 Rich Menu 圖片到 LINE。"""
import logging
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import LINE_CHANNEL_ACCESS_TOKEN
from app.logging_config import setupLogging
from scripts.setup_rich_menu import IMAGE_PATH, RICH_MENU_MAIN


LINE_API = "https://api.line.me/v2/bot"
LINE_DATA_API = "https://api-data.line.me/v2/bot"
logger = logging.getLogger(__name__)


def main():
    imagePath = Path(IMAGE_PATH)
    if not imagePath.exists():
        raise FileNotFoundError(f"找不到 Rich Menu 圖片：{imagePath}")

    headers = {"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}"}
    with httpx.Client(timeout=30, headers=headers) as client:
        richMenuId = _createRichMenu(client)
        _uploadImage(client, richMenuId, imagePath)
        _setDefault(client, richMenuId)
        logger.info("rich menu deployed: %s", richMenuId)


def _createRichMenu(client):
    response = client.post(
        f"{LINE_API}/richmenu",
        json=RICH_MENU_MAIN,
        headers={"Content-Type": "application/json"},
    )
    response.raise_for_status()
    return response.json()["richMenuId"]


def _uploadImage(client, richMenuId, imagePath):
    with imagePath.open("rb") as fileObj:
        response = client.post(
            f"{LINE_DATA_API}/richmenu/{richMenuId}/content",
            content=fileObj.read(),
            headers={"Content-Type": "image/png"},
        )
    response.raise_for_status()


def _setDefault(client, richMenuId):
    response = client.post(f"{LINE_API}/user/all/richmenu/{richMenuId}")
    response.raise_for_status()


if __name__ == "__main__":
    setupLogging()
    main()
