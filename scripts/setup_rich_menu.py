"""
產生 Rich Menu 設定參考資料。
先執行 scripts/generate_rich_menu_image.py 產出背景圖，再依這份設定建立並上傳到 LINE。
"""

IMAGE_PATH = "assets/rich_menu/rich_menu_main.png"

RICH_MENU_MAIN = {
    "size": {"width": 2500, "height": 1686},
    "selected": True,
    "name": "TWSE Bot Main Menu",
    "chatBarText": "台股助理",
    "areas": [
        {
            "bounds": {"x": 0, "y": 0, "width": 833, "height": 843},
            "action": {"type": "postback", "label": "今日推薦", "data": "task=reco_today", "displayText": "今日推薦"},
        },
        {
            "bounds": {"x": 833, "y": 0, "width": 834, "height": 843},
            "action": {"type": "postback", "label": "我的最愛", "data": "task=watchlist_view", "displayText": "我的最愛"},
        },
        {
            "bounds": {"x": 1667, "y": 0, "width": 833, "height": 843},
            "action": {"type": "postback", "label": "追蹤提醒", "data": "task=sell_alerts", "displayText": "追蹤提醒"},
        },
        {
            "bounds": {"x": 0, "y": 843, "width": 833, "height": 843},
            "action": {
                "type": "postback",
                "label": "查個股",
                "data": "task=query_stock",
                "displayText": "查個股",
                "inputOption": "openKeyboard",
                "fillInText": "查 台積電",
            },
        },
        {
            "bounds": {"x": 833, "y": 843, "width": 834, "height": 843},
            "action": {
                "type": "postback",
                "label": "問 AI",
                "data": "task=ai_chat",
                "displayText": "問 AI",
                "inputOption": "openKeyboard",
            },
        },
        {
            "bounds": {"x": 1667, "y": 843, "width": 833, "height": 843},
            "action": {"type": "postback", "label": "每日摘要", "data": "task=daily_summary", "displayText": "每日摘要"},
        },
    ],
}


if __name__ == "__main__":
    import json

    print("=== Rich Menu 設定 ===")
    print(json.dumps(RICH_MENU_MAIN, ensure_ascii=False, indent=2))
    print(f"\n背景圖路徑：{IMAGE_PATH}")
