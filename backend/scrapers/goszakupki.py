"""
Парсер goszakupki.by — восстановлен на основе рабочего GoszakupkiParser.py v19.12
✅ Те же селекторы: .table.table-hover.table-tds--word-break tbody tr
✅ Та же кнопка поиска: #findTenders
✅ Та же модалка скачивания: #fileInfo
✅ То же извлечение контактов: .panel-primary
✅ channel='msedge'
"""
import asyncio
import logging
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from playwright.async_api import Page, async_playwright

logger = logging.getLogger(__name__)
SESSION_FILE = Path("goszakupki_state.json")
DOWNLOAD_DIR = Path("uploads/goszakupki")
MIN_VALID_FILE_SIZE = 1024

# ===== АНТИ-БЛОКИРОВКА =====
MIN_DELAY_BETWEEN_CARDS = 3.0
MAX_DELAY_BETWEEN_CARDS = 5.0
MIN_DELAY_BETWEEN_PAGES = 4.0
MAX_DELAY_BETWEEN_PAGES = 7.0
MIN_DELAY_BETWEEN_TASKS = 5.0
MAX_DELAY_BETWEEN_TASKS = 10.0
BLOCKED_WAIT_TIME = 60
# ===========================

# Маппинги из GoszakupkiParser.py
PROC_MAP = {
    'электронный аукцион': 'Auction',
    'запрос ценовых предложений': 'Request',
    'закупка из одного источника на этп': 'eSingleSource',
    'закупка из одного источника (в электронном виде)': 'singleSource',
    'открытый конкурс (в электронном виде)': 'eTrade',
    'открытый конкурс': 'eTrade',
    'двухэтапный конкурс (первый этап)': 'twoStageFirst',
    'двухэтапный конкурс (второй этап)': 'twoStageSecond',
    'закупка из одного источника': 'singleSource',
    'конкурс с ограниченным участием': 'Limited',
    'запрос о предоставлении сведений': 'Request',
    'заявка о ценах (тарифах) на тпу': 'MarketingForPrice',
}

REG_MAP = {
    'брестская область': '1', 'витебская область': '2',
    'гомельская область': '3', 'гродненская область': '4',
    'минская область': '5', 'могилёвская область': '6',
    'г. минск': '7', 'минск': '7',
}

STAT_MAP = {
    'подача предложений': 'Submission',
    'рассмотрение предложений': 'Examination',
    'проведение торгов': 'Bargain',
    'определение победителя': 'Quantification',
    'подписание договора': 'Signing',
    'завершен': 'Closed',
    'подача документов/сведений': 'SubmissionEss',
}


def _get_codes(items: List[str], mapping: Dict) -> List[str]:
    """Преобразует русские названия в коды сайта (как в GoszakupkiParser.py)."""
    return [mapping.get(item.lower().strip()) for item in items if mapping.get(item.lower().strip())]


def _split_contact_blob(raw: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    if not raw:
        return None, None, None
    text = re.sub(r"\s+", " ", raw).strip()
    email_val = None
    em = re.search(r"[\w.\-+]+@[\w.\-]+\.\w+", text)
    if em:
        email_val = em.group(0).strip()
        text = text.replace(em.group(0), " ")
    phone_matches = re.findall(r"(?:\+375|8\s*\(?0\d{2}\)?|\+?\d{1,3})[\d\s\-()]{6,16}\d", text)
    phone_val = None
    if phone_matches:
        phone_val = ", ".join(p.strip() for p in phone_matches)
        for pm in phone_matches:
            text = text.replace(pm, " ")
    name_clean = re.sub(r"(?i)\b(?:тел\.?|телефон|факс|моб\.?|e-mail|email|эл\.?\s*почта|контактное\s+лицо)[:\s]*", " ", text)
    name_clean = re.sub(r"[,;/|]+", " ", name_clean)
    name_clean = re.sub(r"\s+", " ", name_clean).strip(" .-")
    person_val = name_clean if len(name_clean) >= 3 else None
    return person_val, phone_val, email_val


async def _safe_sleep(min_sec: float, max_sec: float):
    await asyncio.sleep(random.uniform(min_sec, max_sec))


class GoszakupkiScraper:
    def __init__(
        self,
        keywords: Optional[List[str]] = None,
        okr_codes: Optional[List[str]] = None,
        customer_unps: Optional[List[str]] = None,
        region: Optional[str] = None,
        industry: Optional[str] = None,
        tender_types: Optional[List[str]] = None,
        statuses: Optional[List[str]] = None,
        financing_sources: Optional[List[str]] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        pages_per_query: int = 2,
        download_files: bool = True,
    ):
        self.base_url = "https://goszakupki.by"
        self.keywords = [k.strip() for k in (keywords or []) if k and k.strip()]
        self.okr_codes = [c.strip() for c in (okr_codes or []) if c and c.strip()]
        self.customer_unps = [u.strip() for u in (customer_unps or []) if u and u.strip()]
        self.region = (region or "").strip() or None
        self.industry = (industry or "").strip() or None
        self.tender_types = [t.strip() for t in (tender_types or []) if t and t.strip()]
        self.statuses = [s.strip() for s in (statuses or []) if s and s.strip()]
        self.financing_sources = [f.strip() for f in (financing_sources or []) if f and f.strip()]
        self.min_amount = min_amount
        self.max_amount = max_amount
        self.pages_per_query = pages_per_query
        self.download_files = download_files
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    def _build_search_tasks(self) -> List[Tuple[str, Optional[str], Optional[str]]]:
        tasks: List[Tuple[str, Optional[str], Optional[str]]] = []
        if self.keywords and self.customer_unps:
            for kw in self.keywords:
                for unp in self.customer_unps:
                    tasks.append((f"предмет='{kw}', УНП={unp}", kw, unp))
        elif self.keywords:
            for kw in self.keywords:
                tasks.append((f"предмет='{kw}'", kw, None))
        elif self.customer_unps:
            for unp in self.customer_unps:
                tasks.append((f"УНП={unp}", None, unp))
        else:
            tasks.append(("поиск по расширенным полям", None, None))
        return tasks

    async def _fill_form_and_submit(
        self, page: Page, subject_text: Optional[str], customer_unp: Optional[str],
    ) -> bool:
        """Заполняет форму поиска — как в GoszakupkiParser.py."""
        try:
            await page.goto(f"{self.base_url}/tenders/posted", wait_until="domcontentloaded", timeout=30000)
            await _safe_sleep(1, 2)

            # Ждём форму поиска (как в рабочем парсере)
            try:
                await page.wait_for_selector("#tenderssearch-text", state="visible", timeout=15000)
            except Exception:
                logger.warning("⚠️ Форма поиска не найдена, перезагружаем...")
                await page.goto(f"{self.base_url}/tenders/posted", wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_selector("#tenderssearch-text", state="visible", timeout=10000)

            # Раскрываем расширенный поиск (как в GoszakupkiParser.py)
            try:
                toggle = page.locator(".toggle-btn").first
                if await toggle.count() > 0:
                    is_hidden = await page.locator(".toggle-block").is_hidden()
                    if is_hidden:
                        await toggle.click()
                        await asyncio.sleep(0.5)
            except Exception:
                pass

            # Очищаем и заполняем ключевые слова (как в GoszakupkiParser.py)
            await page.evaluate("$('#tenderssearch-text').val('').trigger('change')")
            await asyncio.sleep(0.1)

            if subject_text:
                safe_keyword = subject_text.replace("'", "\\'").replace('"', '\\"')
                await page.evaluate(f"$('#tenderssearch-text').val('{safe_keyword}').trigger('change')")
                await _safe_sleep(0.3, 0.6)

            if customer_unp:
                await page.fill("#tenderssearch-unp", customer_unp)
                await _safe_sleep(0.3, 0.6)

            # Типы процедур (как в GoszakupkiParser.py)
            await page.evaluate("$('#tenderssearch-type').val([]).trigger('change')")
            if self.tender_types:
                # Преобразуем русские названия в коды
                codes = _get_codes(self.tender_types, PROC_MAP)
                if codes:
                    import json
                    await page.evaluate(f"$('#tenderssearch-type').val({json.dumps(codes)}).trigger('change')")

            # Статусы (как в GoszakupkiParser.py)
            await page.evaluate("$('#tenderssearch-status').val([]).trigger('change')")
            if self.statuses:
                codes = _get_codes(self.statuses, STAT_MAP)
                if codes:
                    import json
                    await page.evaluate(f"$('#tenderssearch-status').val({json.dumps(codes)}).trigger('change')")
                else:
                    # Если не нашли коды — используем как есть
                    import json
                    await page.evaluate(f"$('#tenderssearch-status').val({json.dumps(self.statuses)}).trigger('change')")

            # Регионы (как в GoszakupkiParser.py)
            await page.evaluate("$('#tenderssearch-region').val([]).trigger('change')")
            if self.region:
                region_parts = [r.strip() for r in re.split(r"[,;]+", self.region) if r.strip()]
                codes = _get_codes(region_parts, REG_MAP)
                if codes:
                    import json
                    await page.evaluate(f"$('#tenderssearch-region').val({json.dumps(codes)}).trigger('change')")

            # Нажимаем кнопку поиска (как в GoszakupkiParser.py)
            try:
                await page.wait_for_selector("#findTenders", state="visible", timeout=10000)
                await page.click("#findTenders")
            except Exception:
                logger.warning("⚠️ Кнопка 'Найти' не найдена, нажимаем Enter...")
                await page.locator("#tenderssearch-text").press("Enter")

            await page.wait_for_load_state("domcontentloaded")
            await asyncio.sleep(2)
            return True

        except Exception as e:
            logger.error(f"Ошибка заполнения формы: {e}")
            return False

    async def _extract_rows_from_current_page(self, page: Page) -> List[Dict[str, str]]:
        """Парсит таблицу закупок — ТОЧНО как в GoszakupkiParser.py."""
        try:
            # ТОЧНЫЙ селектор из GoszakupkiParser.py
            rows = await page.query_selector_all(".table.table-hover.table-tds--word-break tbody tr")
            if not rows:
                rows = await page.query_selector_all("table.table-hover tbody tr")
            if not rows:
                return []
        except Exception:
            return []

        results = []
        for row in rows:
            try:
                cols = await row.query_selector_all("td")
                if len(cols) < 6:
                    continue

                # ТОЧНАЯ логика из GoszakupkiParser.py
                number = (await cols[0].inner_text()).strip().split("\n")[0]
                org_subject = (await cols[1].inner_text()).strip()
                parts = org_subject.split("\n\n")
                org = parts[0].strip() if len(parts) > 0 else ""
                subject = parts[1].strip() if len(parts) > 1 else org
                proc_type = (await cols[2].inner_text()).strip() if len(cols) > 2 else ""
                status = (await cols[3].inner_text()).strip() if len(cols) > 3 else ""
                deadline = (await cols[4].inner_text()).strip() if len(cols) > 4 else ""
                price = (await cols[5].inner_text()).strip() if len(cols) > 5 else ""

                if price and price != "-":
                    price = re.sub(r"[^\d.,\s]", "", price).strip()

                link_el = await cols[1].query_selector('a[href*="/"]')
                url = await link_el.get_attribute("href") if link_el else ""
                if url and not url.startswith("http"):
                    url = self.base_url + url

                if not number or not subject:
                    continue

                results.append({
                    "col0": number,
                    "link_txt": subject,
                    "subj_raw": org_subject,
                    "tender_type": proc_type,
                    "status_txt": status,
                    "end_txt": deadline,
                    "price_txt": price,
                    "href": url,
                })
            except Exception as e:
                logger.debug(f"Ошибка парсинга строки: {e}")

        return results

    async def _extract_contacts(self, page: Page) -> Dict[str, str]:
        """Извлекает контактные данные — ТОЧНО как в GoszakupkiParser.py."""
        contacts = {"contact_person": "", "contact_phone": "", "contact_email": ""}
        try:
            panels = await page.query_selector_all(".panel-primary")
            for panel in panels:
                heading = await panel.query_selector(".panel-heading")
                if heading:
                    heading_text = await heading.inner_text()
                    if any(k in heading_text.lower() for k in ["заказчик", "организатор"]):
                        rows = await panel.query_selector_all("tr")
                        for row in rows:
                            th = await row.query_selector("th")
                            td = await row.query_selector("td")
                            if th and td:
                                th_text = await th.inner_text()
                                if any(k in th_text.lower() for k in ["контакт", "телефон", "фамилии"]):
                                    text = (await td.inner_text()).strip()
                                    if "," in text:
                                        parts = text.split(",")
                                        contacts["contact_person"] = parts[0].strip()
                                        contacts["contact_phone"] = parts[1].strip() if len(parts) > 1 else ""
                                    elif ";" in text:
                                        parts = text.split(";")
                                        contacts["contact_person"] = parts[0].strip()
                                        contacts["contact_phone"] = parts[1].strip() if len(parts) > 1 else ""
                                    else:
                                        phone = re.search(
                                            r"([+]?375[\s\(\)\-]?\d{2}[\s\(\)\-]?\d{3}[\s\(\)\-]?\d{2}[\s\(\)\-]?\d{2})",
                                            text,
                                        )
                                        if phone:
                                            contacts["contact_phone"] = phone.group(1).strip()
                                            contacts["contact_person"] = text.replace(contacts["contact_phone"], "").strip()
                                        else:
                                            contacts["contact_person"] = text
                                    return contacts
        except Exception as e:
            logger.debug(f"Ошибка извлечения контактов: {e}")
        return contacts

    async def _download_file_via_modal(self, page: Page, href: str, target: Path) -> bool:
        """Скачивает файл через модалку #fileInfo — ТОЧНО как в GoszakupkiParser.py."""
        try:
            file_link = page.locator(f'a[href*="{href}"]').first
            if await file_link.count() == 0:
                file_link = page.locator(f'a:has-text("{target.name}")').first
            if await file_link.count() == 0:
                logger.warning(f"Ссылка на файл не найдена: {target.name}")
                return False

            await file_link.scroll_into_view_if_needed()
            await asyncio.sleep(0.3)
            await file_link.click()

            try:
                modal = page.locator("#fileInfo")
                await modal.wait_for(state="visible", timeout=5000)
            except Exception:
                logger.warning(f"Модалка #fileInfo не появилась: {target.name}")
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.5)
                return False

            try:
                download_btn = modal.locator("a[href]").first
                if await download_btn.count() == 0:
                    logger.warning(f"Кнопка скачивания не найдена в модалке для {target.name}")
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.5)
                    return False

                async with page.expect_download(timeout=30000) as download_info:
                    await download_btn.click()
                download = await download_info.value
                await download.save_as(str(target))

                if not target.exists():
                    logger.warning(f"Файл не создан: {target.name}")
                    return False

                size = target.stat().st_size
                if size < MIN_VALID_FILE_SIZE:
                    head = target.read_bytes()[:200].lower()
                    looks_like_html = b"<html" in head or b"<!doctype" in head
                    logger.warning(
                        f"Файл {target.name} слишком маленький ({size} байт)"
                        + (" — HTML-заглушка" if looks_like_html else "")
                        + ". Удаляю."
                    )
                    target.unlink(missing_ok=True)
                    return False

                logger.info(f"✅ Скачан файл {target.name} ({size:,} байт)")
                return True

            except Exception as btn_err:
                logger.warning(f"Ошибка кнопки скачивания: {btn_err}")
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.5)
                return False
            finally:
                try:
                    close_btn = modal.locator(".close, button:has-text('Закрыть')").first
                    if await close_btn.count() > 0:
                        await close_btn.click()
                    else:
                        await page.keyboard.press("Escape")
                    await asyncio.sleep(0.5)
                except Exception:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.5)

        except Exception as e:
            logger.warning(f"Не удалось скачать файл {target.name}: {e}")
            if target.exists() and target.stat().st_size < MIN_VALID_FILE_SIZE:
                target.unlink(missing_ok=True)
            return False

    async def _parse_tender_card(self, page: Page, url: str, source_id: str) -> Dict[str, Any]:
        info: Dict[str, Any] = {"lots": [], "files": []}
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            await _safe_sleep(1, 2)
            await page.wait_for_selector("table", timeout=10000)

            # Извлекаем контакты (как в GoszakupkiParser.py)
            contacts = await self._extract_contacts(page)
            if contacts.get("contact_person"):
                info["customer_contact_person"] = contacts["contact_person"][:250]
            if contacts.get("contact_phone"):
                info["customer_contact_phone"] = contacts["contact_phone"][:150]

            card_data = await page.evaluate(
                """() => {
                    const pairs = [];
                    document.querySelectorAll('table tr').forEach(tr => {
                        const th = tr.querySelector('th');
                        const tds = tr.querySelectorAll('td');
                        if (th && tds.length > 0) {
                            const k = (th.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                            const v = (tds[0].innerText || '').replace(/\\s+/g, ' ').trim();
                            if (k && v) pairs.push([k, v]);
                        } else if (tds.length === 2) {
                            const k = (tds[0].innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                            const v = (tds[1].innerText || '').replace(/\\s+/g, ' ').trim();
                            if (k && v && k.length < 120) pairs.push([k, v]);
                        }
                    });
                    const lots = [];
                    document.querySelectorAll('table').forEach(tbl => {
                        if (lots.length > 0) return;
                        const headTxt = (tbl.innerText || '').toLowerCase();
                        if (headTxt.includes('окрб') && (headTxt.includes('количество') || headTxt.includes('стоимость'))) {
                            tbl.querySelectorAll('tbody tr').forEach(tr => {
                                const tds = Array.from(tr.querySelectorAll('td'));
                                if (!tds.length) return;
                                const texts = tds.map(c => (c.innerText || '').replace(/\\s+/g, ' ').trim());
                                lots.push(texts);
                            });
                        }
                    });
                    const files = [];
                    const seenF = new Set();
                    document.querySelectorAll("a[href*='get-file']").forEach(a => {
                        const href = (a.getAttribute('href') || '').trim();
                        const name = (a.innerText || '').replace(/\\s+/g, ' ').trim();
                        if (href && name && !seenF.has(href)) {
                            seenF.add(href);
                            files.push({href, name});
                        }
                    });
                    return { pairs: pairs, lots: lots, files: files, bodyText: document.body ? document.body.innerText : '' };
                }"""
            )

            for k, v in card_data.get("pairs") or []:
                if not v or v == "—":
                    continue
                if "наименование предмета закупки" in k or k == "предмет закупки":
                    info["title"] = v
                elif "полное наименование заказчика" in k or k in ("заказчик", "организатор"):
                    info["customer_name"] = v
                elif "унп" in k and "customer_unp" not in info:
                    m = re.search(r"\b\d{9}\b", v)
                    if m:
                        info["customer_unp"] = m.group(0)
                elif any(x in k for x in ("место нахождения", "адрес заказчика")):
                    info["customer_address"] = v
                elif any(x in k for x in ("контактное лицо", "фио", "фамилия")):
                    person_p, phone_p, email_p = _split_contact_blob(v)
                    if person_p and "customer_contact_person" not in info:
                        info["customer_contact_person"] = person_p[:250]
                    if phone_p and "customer_contact_phone" not in info:
                        info["customer_contact_phone"] = phone_p[:150]
                    if email_p and "customer_contact_email" not in info:
                        info["customer_contact_email"] = email_p[:150]
                elif "телефон" in k or "факс" in k:
                    person_p, phone_p, email_p = _split_contact_blob(v)
                    if phone_p and "customer_contact_phone" not in info:
                        info["customer_contact_phone"] = phone_p[:150]
                    elif "customer_contact_phone" not in info:
                        info["customer_contact_phone"] = v[:150]
                    if person_p and "customer_contact_person" not in info:
                        info["customer_contact_person"] = person_p[:250]
                    if email_p and "customer_contact_email" not in info:
                        info["customer_contact_email"] = email_p[:150]
                elif any(x in k for x in ("электронной почты", "e-mail", "email")):
                    em = re.search(r"[\w.\-+]+@[\w.\-]+\.\w+", v)
                    if "customer_contact_email" not in info:
                        info["customer_contact_email"] = (em.group(0) if em else v)[:150]
                elif "финансирован" in k or "источник средств" in k:
                    info["financing_source"] = v[:1000]
                elif ("отрасль" in k or "предмет закупки" in k) and "industry" not in info:
                    info["industry"] = v[:200]
                elif any(x in k for x in ("место поставки", "адрес поставки")):
                    info["delivery_address"] = v[:500]

            lot_idx = 0
            for texts in card_data.get("lots") or []:
                row_joined = re.sub(r"\s+", " ", " ".join(texts)).strip()
                if not row_joined:
                    continue
                okr_match = re.search(r"\d{2}\.\d{2}\.\d{2}\.\d{3}", row_joined)
                okr_code = okr_match.group(0) if okr_match else None
                is_lot_meta_row = (
                    len(texts) <= 2
                    or "срок поставки:" in row_joined.lower()
                    or "место поставки товара" in row_joined.lower()
                )
                if is_lot_meta_row:
                    if okr_code and info["lots"] and not info["lots"][-1].get("okr_code"):
                        info["lots"][-1]["okr_code"] = okr_code
                    continue
                clean_candidates = [t for t in texts if not re.fullmatch(r"[\d\s.,]+", t)]
                title_val = max(clean_candidates, key=len) if clean_candidates else ""
                if not title_val:
                    continue
                qty_val = None
                for t in texts:
                    if re.search(r"\d+\s*(шт|м|кг|т|компл|усл|л|кв\.м|куб\.м|ед)\b", t.lower()):
                        qty_val = t
                        break
                lot_idx += 1
                info["lots"].append({
                    "lot_number": lot_idx,
                    "title": title_val[:500],
                    "quantity": (qty_val or title_val)[:500],
                    "okr_code": okr_code,
                    "amount": self._clean_price(texts[-1]) if texts else 0.0,
                })

            body_txt = card_data.get("bodyText") or ""
            if "customer_contact_email" not in info:
                for em in re.findall(r"[\w.\-+]+@[\w.\-]+\.\w+", body_txt):
                    if not any(skip in em.lower() for skip in ("goszakupki.by", "nepc.by")):
                        info["customer_contact_email"] = em
                        break
            if "customer_contact_phone" not in info:
                pm = re.search(r"(?:тел\.?|телефон|контакт)[:\s]+(\+?\d[\d\s\-()]{6,18}\d)", body_txt, re.I)
                if pm:
                    info["customer_contact_phone"] = pm.group(1).strip()

            for f_item in card_data.get("files") or []:
                href = f_item.get("href") or ""
                name = f_item.get("name") or ""
                ext_match = re.search(r"\.(docx?|xlsx?|pdf|zip|rar)(?:$|\?)", name.lower())
                ext = ext_match.group(1) if ext_match else "file"
                full_file_url = href if href.startswith("http") else f"{self.base_url}{href}"
                local_path = full_file_url

                if self.download_files:
                    tender_dir = DOWNLOAD_DIR / re.sub(r"[^\w\-]", "_", source_id)
                    tender_dir.mkdir(parents=True, exist_ok=True)
                    safe_name = re.sub(r"[^\w.\-а-яА-ЯёЁ ]", "_", name)[:120]
                    if ext != "file" and not safe_name.lower().endswith(f".{ext}"):
                        safe_name += f".{ext}"
                    target = tender_dir / safe_name

                    if target.exists() and target.stat().st_size >= MIN_VALID_FILE_SIZE:
                        logger.info(f"Файл {safe_name} уже скачан ({target.stat().st_size:,} байт) — пропускаю")
                        local_path = str(target)
                    else:
                        ok = await self._download_file_via_modal(page, href, target)
                        if ok:
                            local_path = str(target)
                        await _safe_sleep(1, 2)

                info["files"].append({
                    "filename": name[:500],
                    "file_path": local_path[:1000],
                    "file_type": ext[:10],
                    "status": "ready",
                })
        except Exception as e:
            logger.warning(f"Ошибка разбора карточки {url}: {e}")
        return info

    def _clean_price(self, price_str: str) -> float:
        clean = re.sub(r"[^\d.,]", "", price_str).replace(",", ".")
        try:
            return float(clean) if clean else 0.0
        except ValueError:
            return 0.0

    def _parse_date(self, date_str: str) -> Optional[datetime]:
        m = re.search(r"\d{2}\.\d{2}\.\d{4}", date_str)
        if not m:
            return None
        try:
            return datetime.strptime(m.group(0), "%d.%m.%Y")
        except ValueError:
            return None

    def _map_status(self, status: str) -> str:
        status_map = {
            "Подача предложений": "submission",
            "Рассмотрение предложений": "examination",
            "Проведение торгов": "bargain",
            "Определение победителя": "quantification",
            "Подписание договора": "signing",
            "Завершен": "closed",
            "Подача документов/сведений": "submission",
        }
        return status_map.get(status, "active")

    async def run(self) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen_ids = set()
        tasks = self._build_search_tasks()

        async with async_playwright() as p:
            # channel='msedge' как в GoszakupkiParser.py
            try:
                browser = await p.chromium.launch(
                    headless=True,
                    channel="msedge",
                    args=["--disable-blink-features=AutomationControlled"],
                )
            except Exception:
                try:
                    browser = await p.chromium.launch(
                        headless=True,
                        channel="chrome",
                        args=["--disable-blink-features=AutomationControlled"],
                    )
                except Exception:
                    browser = await p.chromium.launch(
                        headless=True,
                        args=["--disable-blink-features=AutomationControlled"],
                    )

            ctx_kwargs: Dict[str, Any] = {
                "viewport": {"width": 1920, "height": 1080},
                "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
                "accept_downloads": True,
                "ignore_https_errors": True,
            }
            if SESSION_FILE.exists():
                ctx_kwargs["storage_state"] = str(SESSION_FILE)
            context = await browser.new_context(**ctx_kwargs)
            page = await context.new_page()

            try:
                for task_idx, (label, subject_text, customer_unp) in enumerate(tasks, 1):
                    logger.info(f"[goszakupki.by] Запрос {task_idx}/{len(tasks)}: {label}")

                    if task_idx > 1:
                        logger.info(f"⏳ Пауза между запросами ({MIN_DELAY_BETWEEN_TASKS}-{MAX_DELAY_BETWEEN_TASKS} сек)...")
                        await _safe_sleep(MIN_DELAY_BETWEEN_TASKS, MAX_DELAY_BETWEEN_TASKS)

                    ok = await self._fill_form_and_submit(page, subject_text, customer_unp)
                    if not ok:
                        continue

                    for page_num in range(1, self.pages_per_query + 1):
                        if page_num > 1:
                            logger.info(f"⏳ Пауза между страницами ({MIN_DELAY_BETWEEN_PAGES}-{MAX_DELAY_BETWEEN_PAGES} сек)...")
                            await _safe_sleep(MIN_DELAY_BETWEEN_PAGES, MAX_DELAY_BETWEEN_PAGES)

                            next_link = page.locator(f".pagination a:has-text('{page_num}')").first
                            if await next_link.count() == 0:
                                break
                            try:
                                await next_link.click()
                                await page.wait_for_load_state("domcontentloaded")
                                await asyncio.sleep(1.5)
                            except Exception:
                                await asyncio.sleep(2)

                        raw_rows = await self._extract_rows_from_current_page(page)
                        if not raw_rows:
                            break

                        for r in raw_rows:
                            href = r.get("href") or ""
                            col0_txt = r.get("col0") or ""
                            source_url = href if href.startswith("http") else f"{self.base_url}{href}"
                            id_from_url = re.search(r"/(\d+)(?:$|\?)", href)
                            source_id = col0_txt if col0_txt else (id_from_url.group(1) if id_from_url else href)
                            if source_id in seen_ids:
                                continue
                            seen_ids.add(source_id)

                            link_txt = r.get("link_txt") or ""
                            parts = [x.strip() for x in (r.get("subj_raw") or "").split("\n") if x.strip()]
                            if link_txt:
                                title = link_txt
                                other_parts = [pt for pt in parts if pt != link_txt]
                                customer_name = other_parts[0] if other_parts else ""
                            else:
                                title = parts[-1] if parts else source_id
                                customer_name = parts[0] if len(parts) > 1 else ""

                            item = {
                                "source": "goszakupki.by",
                                "source_id": source_id,
                                "source_url": source_url,
                                "title": title,
                                "customer_name": customer_name,
                                "tender_type": r.get("tender_type") or "",
                                "status": self._map_status(r.get("status_txt") or ""),
                                "submission_end": self._parse_date(r.get("end_txt") or ""),
                                "amount": self._clean_price(r.get("price_txt") or ""),
                                "currency": "BYN",
                            }

                            logger.info(f"[{len(results)+1}] Разбор карточки {source_id}")
                            try:
                                details = await self._parse_tender_card(page, source_url, source_id)
                                item.update(details)
                            except Exception as card_err:
                                logger.warning(f"Ошибка разбора карточки {source_id}: {card_err}")

                            results.append(item)
                            await _safe_sleep(MIN_DELAY_BETWEEN_CARDS, MAX_DELAY_BETWEEN_CARDS)
            finally:
                await browser.close()

        return results