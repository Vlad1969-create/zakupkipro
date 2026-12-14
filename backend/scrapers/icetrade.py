import asyncio
import hashlib
import httpx
import logging
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, Page

logger = logging.getLogger(__name__)

SESSION_FILE = Path("icetrade_state.json")
DOWNLOAD_DIR = Path("uploads/icetrade")
MIN_VALID_FILE_SIZE = 1024

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

# Анти-блокировка
MIN_DELAY = 5.0
MAX_DELAY = 8.0
BLOCKED_WAIT_TIME = 120
MAX_RETRIES = 3
MAX_CARDS_TO_PARSE = 10  # жёсткий лимит карточек за запуск

BASE_SEARCH_URL = "https://icetrade.by/search/auctions"

# Маппинг типов процедур → параметры URL
PROC_MAP = {
    "auction": "t[Auction]", "etrade": "t[eTrade]", "request": "t[Request]",
    "singlesource": "t[singleSource]", "trade": "t[Trade]", "limited": "t[Limited]",
    "twostagefirst": "t[twoStageFirst]", "twostagesecond": "t[twoStageSecond]",
    "marketing": "t[Marketing]", "marketingforprice": "t[MarketingForPrice]",
    "negotiations": "t[negotiations]", "contractingtrades": "t[contractingTrades]",
    "socialorder": "t[socialOrder]", "other": "t[Other]",
}

# Маппинг регионов → параметры URL
REG_MAP = {
    "брестская": "r[1]", "витебская": "r[2]", "гомельская": "r[3]",
    "гродненская": "r[4]", "минская": "r[5]", "могилевская": "r[6]",
    "могилёвская": "r[6]", "г. минск": "r[7]", "г минск": "r[7]", "минск": "r[7]",
}


class IceTradeScraper:
    """Парсер icetrade.by с защитой от блокировки (429/403)."""

    def __init__(
        self,
        keywords: Optional[List[str]] = None,
        okr_codes: Optional[List[str]] = None,
        customer_unps: Optional[List[str]] = None,
        region: Optional[str] = None,
        tender_types: Optional[List[str]] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        pages_per_query: int = 1,
        download_files: bool = True,
    ):
        self.base_url = "https://icetrade.by"
        self.keywords = [k.strip() for k in (keywords or []) if k and k.strip()]
        self.okr_codes = [c.strip() for c in (okr_codes or []) if c and c.strip()]
        self.customer_unps = [u.strip() for u in (customer_unps or []) if u and u.strip()]
        self.region = (region or "").strip() or None
        self.tender_types = [t.strip() for t in (tender_types or []) if t and t.strip()]
        self.min_amount = min_amount
        self.max_amount = max_amount
        self.pages_per_query = max(1, min(pages_per_query, 3))  # не больше 3 страниц!
        self.download_files = download_files
        self.headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
        }
        self.last_request_time = 0.0
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # ==================== АНТИ-БЛОКИРОВКА ====================

    async def _safe_delay(self, min_s: float = MIN_DELAY, max_s: float = MAX_DELAY):
        elapsed = time.time() - self.last_request_time
        if elapsed < min_s:
            wait = min_s - elapsed
            logger.info(f"⏱ Ожидание {wait:.1f} сек (анти-блокировка)")
            await asyncio.sleep(wait)
        await asyncio.sleep(random.uniform(min_s, max_s))

    def _is_blocked(self, text: str, status: int) -> bool:
        if status in (403, 429, 503):
            return True
        signals = ["429", "too many requests", "rate limit", "заблокирован",
                   "cloudflare", "captcha", "recaptcha", "access denied"]
        low = text.lower()[:3000]
        return any(s in low for s in signals)

    # ==================== ПОСТРОЕНИЕ URL ====================

    def _build_search_url(self, page: int = 1) -> str:
        params = {
            "search_text": self.keywords[0] if self.keywords else "",
            "search": "Найти",
            "zakup_type[1]": "1",
            "zakup_type[2]": "1",
            "auc_num": "",
            "okrb": self.okr_codes[0] if self.okr_codes else "",
            "company_title": "",
            "establishment": "0",
            "period": "",
            "created_from": "",
            "created_to": "",
            "request_end_from": "",
            "request_end_to": "",
            "sort": "num:desc",
            "onPage": "20",
            "page": str(page),
        }
        # Типы процедур
        if self.tender_types:
            for t in self.tender_types:
                key = PROC_MAP.get(t.lower().strip())
                if key:
                    params[key] = "1"
        else:
            # По умолчанию — все типы
            for key in PROC_MAP.values():
                params[key] = "1"
        # Регионы
        if self.region:
            reg_lower = self.region.lower()
            matched = False
            for name, key in REG_MAP.items():
                if name in reg_lower:
                    params[key] = "1"
                    matched = True
            if not matched:
                for key in REG_MAP.values():
                    params[key] = "1"
        else:
            for key in REG_MAP.values():
                params[key] = "1"
        query = "&".join(f"{k}={v}" for k, v in params.items())
        return f"{BASE_SEARCH_URL}?{query}"

    # ==================== HTTP ====================

    async def _fetch(self, url: str) -> str:
        for attempt in range(1, MAX_RETRIES + 1):
            await self._safe_delay()
            self.headers["User-Agent"] = random.choice(USER_AGENTS)
            try:
                logger.info(f"📥 Запрос {attempt}/{MAX_RETRIES}: {url[:90]}...")
                async with httpx.AsyncClient(
                    headers=self.headers, follow_redirects=True,
                    timeout=25.0, verify=False
                ) as client:
                    resp = await client.get(url)
                    self.last_request_time = time.time()
                    if self._is_blocked(resp.text, resp.status_code):
                        logger.warning(f"🚫 Блокировка (HTTP {resp.status_code}). Пауза {BLOCKED_WAIT_TIME} сек...")
                        await asyncio.sleep(BLOCKED_WAIT_TIME)
                        continue
                    if resp.status_code != 200:
                        logger.error(f"❌ HTTP {resp.status_code}")
                        continue
                    logger.info(f"✅ Получено {len(resp.text):,} байт")
                    return resp.text
            except httpx.HTTPError as e:
                logger.error(f"❌ Ошибка сети: {e}")
                await asyncio.sleep(attempt * 10)
        return ""

    # ==================== ПАРСИНГ ТАБЛИЦЫ ====================

    def _parse_price(self, s: str) -> float:
        clean = re.sub(r"[^\d.,]", "", s).replace(",", ".")
        try:
            return float(clean) if clean else 0.0
        except ValueError:
            return 0.0

    def _parse_date(self, s: str) -> Optional[datetime]:
        m = re.search(r"\d{2}\.\d{2}\.\d{4}", s or "")
        if not m:
            return None
        try:
            return datetime.strptime(m.group(0), "%d.%m.%Y")
        except ValueError:
            return None

    def parse_table(self, html: str) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html, "lxml")
        rows = soup.select("table tbody tr")
        if not rows:
            rows = soup.find_all("tr")
        tenders = []
        for row in rows:
            cells = row.find_all("td")
            if len(cells) < 5:
                continue
            link = cells[0].find("a", href=True)
            if not link:
                continue
            href = link["href"]
            if not (re.search(r"/(auction|tender|procedure|view)/", href) or "/search/" not in href and href.startswith("/")):
                continue
            title = re.sub(r"\s+", " ", link.get_text(strip=True))
            if len(title) < 5:
                continue
            customer = re.sub(r"\s+", " ", cells[1].get_text(strip=True)) if len(cells) > 1 else ""
            number = re.sub(r"\s+", " ", cells[3].get_text(strip=True)) if len(cells) > 3 else ""
            price = self._parse_price(cells[4].get_text()) if len(cells) > 4 else 0.0
            deadline = self._parse_date(cells[5].get_text()) if len(cells) > 5 else None
            if not number:
                m = re.search(r"/(\d{4}-\d+|\d{6,})/", href)
                number = m.group(1) if m else hashlib.md5(href.encode()).hexdigest()[:12]
            full_url = href if href.startswith("http") else self.base_url + href
            tenders.append({
                "source": "icetrade.by",
                "source_id": number,
                "source_url": full_url,
                "title": title[:500],
                "customer_name": customer[:500],
                "amount": price,
                "currency": "BYN",
                "submission_end": deadline,
                "status": "submission",
                "tender_type": "icetrade.by",
            })
        return tenders

    # ==================== ПАРСИНГ КАРТОЧКИ ====================

    async def _parse_card(self, url: str, source_id: str) -> Dict[str, Any]:
        info: Dict[str, Any] = {"lots": [], "files": []}
        html = await self._fetch(url)
        if not html:
            return info
        soup = BeautifulSoup(html, "lxml")
        text = soup.get_text(" ", strip=True)
        # УНП
        m = re.search(r"\b\d{9}\b", text)
        if m:
            info["customer_unp"] = m.group(0)
        # Телефон
        m = re.search(r"(?:\+375|80)\d[\d\s\-()]{6,14}\d", text)
        if m:
            info["customer_contact_phone"] = m.group(0).strip()[:50]
        # Email
        m = re.search(r"[\w.\-+]+@[\w.\-]+\.\w{2,}", text)
        if m and "icetrade" not in m.group(0):
            info["customer_contact_email"] = m.group(0)[:150]
        # Источник финансирования
        m = re.search(r"(?:Источник финансирования|Финансирование)[:\s]+(.{5,300})", text, re.I)
        if m:
            info["financing_source"] = m.group(1).strip()[:1000]
        # Адрес
        m = re.search(r"(?:Адрес|Место поставки|Место нахождения)[:\s]+(.{10,300})", text, re.I)
        if m:
            info["customer_address"] = m.group(1).strip()[:500]
        # Файлы: ищем ссылки на get-file / download / doc
        for a in soup.find_all("a", href=True):
            href = a["href"]
            name = a.get_text(strip=True)
            if not name or len(name) < 3:
                continue
            if re.search(r"(get-file|download|/file/|\.docx?|\.xlsx?|\.pdf|\.zip|\.rar)", href, re.I):
                ext_m = re.search(r"\.(docx?|xlsx?|pdf|zip|rar)", (name + href).lower())
                ext = ext_m.group(1) if ext_m else "file"
                full_url = href if href.startswith("http") else self.base_url + href
                info["files"].append({
                    "filename": name[:500],
                    "file_path": full_url[:1000],
                    "file_type": ext[:10],
                    "status": "ready",
                })
        return info

    # ==================== СКАЧИВАНИЕ ФАЙЛОВ ====================

    async def _download_files(self, card_url: str, source_id: str, files: List[Dict]) -> List[Dict]:
        if not files:
            return files
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True, args=["--disable-blink-features=AutomationControlled"]
            )
            ctx_kwargs = {
                "viewport": {"width": 1600, "height": 1000},
                "user_agent": random.choice(USER_AGENTS),
                "accept_downloads": True,
                "ignore_https_errors": True,
            }
            if SESSION_FILE.exists():
                ctx_kwargs["storage_state"] = str(SESSION_FILE)
            context = await browser.new_context(**ctx_kwargs)
            page = await context.new_page()
            try:
                await page.goto(card_url, wait_until="domcontentloaded", timeout=30000)
                await asyncio.sleep(1.5)
                tender_dir = DOWNLOAD_DIR / re.sub(r"[^\w\-]", "_", source_id)
                tender_dir.mkdir(parents=True, exist_ok=True)
                for f in files:
                    name = f["filename"]
                    ext = f["file_type"]
                    safe = re.sub(r"[^\w.\-а-яА-ЯёЁ ]", "_", name)[:120]
                    if ext != "file" and not safe.lower().endswith(f".{ext}"):
                        safe += f".{ext}"
                    target = tender_dir / safe
                    if target.exists() and target.stat().st_size >= MIN_VALID_FILE_SIZE:
                        f["file_path"] = str(target)
                        logger.info(f"Файл {safe} уже скачан — пропускаю")
                        continue
                    ok = await self._download_one(page, name, target)
                    if ok:
                        f["file_path"] = str(target)
                    await self._safe_delay(2.0, 3.5)
            finally:
                await browser.close()
        return files

    async def _download_one(self, page: Page, name: str, target: Path) -> bool:
        try:
            link = page.locator(f"a:has-text('{name[:40]}')").first
            if await link.count() == 0:
                return False
            await link.scroll_into_view_if_needed()
            await asyncio.sleep(0.3)
            await link.click()
            await asyncio.sleep(0.8)
            modal = page.locator("#fileInfo, .modal.in, .modal.show").first
            try:
                await modal.wait_for(state="visible", timeout=5000)
            except Exception:
                await page.keyboard.press("Escape")
                return False
            btn = modal.locator("a[href]").first
            if await btn.count() == 0:
                await page.keyboard.press("Escape")
                return False
            async with page.expect_download(timeout=30000) as di:
                await btn.click()
            dl = await di.value
            await dl.save_as(str(target))
            if not target.exists() or target.stat().st_size < MIN_VALID_FILE_SIZE:
                if target.exists():
                    target.unlink()
                return False
            logger.info(f"✅ Скачан {target.name} ({target.stat().st_size:,} байт)")
            close = modal.locator(".close, button:has-text('Закрыть')").first
            if await close.count() > 0:
                await close.click()
            else:
                await page.keyboard.press("Escape")
            await asyncio.sleep(0.4)
            return True
        except Exception as e:
            logger.warning(f"⚠️ Скачивание {name[:30]}: {e}")
            try:
                await page.keyboard.press("Escape")
            except Exception:
                pass
            return False

    # ==================== ГЛАВНЫЙ МЕТОД ====================

    async def run(self) -> List[Dict[str, Any]]:
        logger.info(f"🚀 icetrade.by | keywords={self.keywords} | регион={self.region}")
        results: List[Dict[str, Any]] = []
        seen = set()
        for pg in range(1, self.pages_per_query + 1):
            url = self._build_search_url(pg)
            html = await self._fetch(url)
            if not html:
                break
            page_tenders = self.parse_table(html)
            logger.info(f"📄 Стр. {pg}: {len(page_tenders)} закупок в таблице")
            if not page_tenders:
                break
            # Фильтр по keywords на клиенте (без лишних запросов!)
            filtered = self._filter_by_keywords(page_tenders)
            logger.info(f"🔍 После фильтра по keywords: {len(filtered)}")
            # Ограничиваем карточки
            to_parse = filtered[:MAX_CARDS_TO_PARSE]
            for idx, item in enumerate(to_parse, 1):
                sid = item["source_id"]
                if sid in seen:
                    continue
                seen.add(sid)
                logger.info(f"[{idx}/{len(to_parse)}] Карточка {sid}")
                details = await self._parse_card(item["source_url"], sid)
                item.update(details)
                if self.download_files and item.get("files"):
                    item["files"] = await self._download_files(
                        item["source_url"], sid, item["files"]
                    )
                results.append(item)
            if len(results) >= MAX_CARDS_TO_PARSE:
                logger.info(f"🛑 Достигнут лимит {MAX_CARDS_TO_PARSE} карточек — стоп")
                break
        logger.info(f"✅ icetrade.by итог: {len(results)} закупок")
        return results

    def _filter_by_keywords(self, items: List[Dict]) -> List[Dict]:
        if not self.keywords:
            return items
        out = []
        for it in items:
            hay = (it.get("title", "") + " " + it.get("customer_name", "")).lower()
            if any(k.lower() in hay for k in self.keywords):
                out.append(it)
        return out