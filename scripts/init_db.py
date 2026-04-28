"""手動初始化資料庫腳本"""
import sys
import os
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import initDatabase
from app.logging_config import setupLogging

logger = logging.getLogger(__name__)

if __name__ == "__main__":
    setupLogging()
    initDatabase()
    logger.info("資料庫初始化完成")
