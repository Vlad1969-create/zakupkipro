import httpx
from bs4 import BeautifulSoup
from typing import List, Dict, Any
import logging
import urllib3

# Отключаем надоедливые предупреждения о небезопасном запросе в консоли
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class BaseScraper:
    """Базовый класс для всех парсеров площадок"""
    
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        }

    def fetch_page(self, url: str) -> str:
        """Скачивает HTML-страницу"""
        try:
            # verify=False отключает строгую проверку SSL-сертификатов (решает ошибку на Windows)
            with httpx.Client(headers=self.headers, follow_redirects=True, timeout=15.0, verify=False) as client:
                response = client.get(url)
                response.raise_for_status()
                return response.text
        except httpx.HTTPError as e:
            logger.error(f"Ошибка при скачивании {url}: {e}")
            return ""

    def parse(self, html_content: str) -> List[Dict[str, Any]]:
        """Метод для переопределения в дочерних классах."""
        raise NotImplementedError("Этот метод должен быть реализован в дочернем классе")

    def run(self, url: str) -> List[Dict[str, Any]]:
        """Запускает полный цикл: скачивание -> парсинг"""
        logger.info(f"Начинаем парсинг: {url}")
        html = self.fetch_page(url)
        if not html:
            return []
        return self.parse(html)