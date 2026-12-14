import re
from typing import List, Optional
from sqlalchemy import and_, exists, not_, or_
from app.models.tender import Tender

try:
    from app.models.tender import Lot
except ImportError:
    Lot = None

try:
    from app.models.tender import File as Document
except ImportError:
    try:
        from app.models.document import Document
    except ImportError:
        Document = None

# Коды регионов → текстовые метки для поиска в адресах
REGION_CODE_TO_TEXT = {
    "1": "брест",
    "2": "витебск",
    "3": "гомел",
    "4": "гродн",
    "5": "минск",
    "6": "могилев",
    "7": "г. минск",
}

# Английские коды типов процедур → русские подстроки для поиска
PROC_TYPE_MAP = {
    "auction": "аукцион",
    "etrade": "конкурс",
    "request": "запрос",
    "singlesource": "одного источника",
    "esinglesource": "одного источника",
    "twostagefirst": "двухэтапный",
    "twostagesecond": "двухэтапный",
    "marketing": "заявка",
    "marketingforprice": "заявка о ценах",
    "costlimit": "заявка о ценах",
    "limited": "ограниченным",
    "other": "",
    "negotiations": "переговор",
    "contractingtrades": "подрядные торги",
    "socialorder": "социальный",
    "trade": "торг",
}

# Статусы сайта → статусы в БД
STATUS_MAP = {
    "submission": "submission",
    "submissioness": "submission",
    "examination": "examination",
    "examinationess": "examination",
    "bargain": "bargain",
    "waitingforbargain": "bargain",
    "quantification": "quantification",
    "signing": "signing",
    "providerselected": "signing",
    "closed": "closed",
    "canceled": "closed",
    "manque": "closed",
    "manqueess": "closed",
    "paused": "active",
    "preselection": "active",
    "docsapproval": "active",
    "different": "active",
}


def _stem_word(word: str) -> str:
    w = word.strip().lower()
    if len(w) <= 3:
        return w
    if re.search(r"[а-яё]", w):
        if len(w) > 6:
            return w[:-2]
        if len(w) > 4:
            return w[:-1]
    return w


def _split_phrases(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    parts = re.split(r"[,;\n]+", raw)
    return [p.strip() for p in parts if len(p.strip()) >= 2]


def _split_simple(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [x.strip() for x in re.split(r"[,;\s]+", raw) if x.strip()]


def _phrase_words(phrase: str) -> List[str]:
    tokens = re.findall(r"[а-яА-ЯёЁa-zA-Z0-9-]+", phrase)
    return [t for t in tokens if len(t) >= 2]


def word_match_expr(word: str, expert_mode: bool):
    stem = _stem_word(word)
    pattern = f"%{stem}%"
    checks = [
        Tender.title.ilike(pattern),
        Tender.customer_name.ilike(pattern),
    ]
    if expert_mode:
        if Lot is not None:
            lot_conds = [Lot.title.ilike(pattern)]
            if hasattr(Lot, "description"):
                lot_conds.append(Lot.description.ilike(pattern))
            checks.append(
                exists().where(and_(Lot.tender_id == Tender.id, or_(*lot_conds)))
            )
        if Document is not None and hasattr(Document, "extracted_text"):
            checks.append(
                exists().where(
                    and_(
                        Document.tender_id == Tender.id,
                        Document.extracted_text.ilike(pattern),
                    )
                )
            )
    return or_(*checks)


def _phrase_match_expr(phrase: str, expert_mode: bool):
    words = _phrase_words(phrase)
    if not words:
        return None
    if len(words) == 1:
        return word_match_expr(words[0], expert_mode)
    # Для коротких фраз (2 слова) — AND, для длинных — OR (мягче)
    if len(words) <= 2:
        return and_(*[word_match_expr(w, expert_mode) for w in words])
    return or_(*[word_match_expr(w, expert_mode) for w in words])


def build_filter_conditions(
    keywords: Optional[str] = None,
    exclude_keywords: Optional[str] = None,
    expert_mode: bool = False,
    okr_codes: Optional[str] = None,
    customer_unps: Optional[str] = None,
    sources: Optional[str] = None,
    industry: Optional[str] = None,
    region: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    statuses: Optional[str] = None,
    tender_types: Optional[str] = None,
    financing_sources: Optional[str] = None,
) -> list:
    conditions = []

    # 1. Ключевые слова
    kw_phrases = _split_phrases(keywords)
    if kw_phrases:
        exprs = [e for e in (_phrase_match_expr(ph, expert_mode) for ph in kw_phrases) if e is not None]
        if exprs:
            conditions.append(or_(*exprs))

    # 2. Минус-слова
    ex_phrases = _split_phrases(exclude_keywords)
    for ph in ex_phrases:
        ex_expr = _phrase_match_expr(ph, expert_mode)
        if ex_expr is not None:
            conditions.append(not_(ex_expr))

    # 3. ОКРБ
    if okr_codes and Lot is not None and hasattr(Lot, "okr_code"):
        codes = _split_simple(okr_codes)
        if codes:
            conditions.append(
                exists().where(
                    and_(Lot.tender_id == Tender.id, or_(*[Lot.okr_code.ilike(f"{c}%") for c in codes]))
                )
            )

    # 4. УНП
    if customer_unps:
        unps = _split_simple(customer_unps)
        if unps:
            conditions.append(Tender.customer_unp.in_(unps))

    # 5. Площадки
    if sources:
        src_list = _split_simple(sources)
        if src_list:
            conditions.append(Tender.source.in_(src_list))

    # 6. Отрасль
    if industry:
        conditions.append(Tender.industry.ilike(f"%{industry.strip()}%"))

    # 7. РЕГИОН — конвертируем коды "5,7" в текст "минск"
    if region:
        parts = _split_simple(region)
        text_terms = []
        for p in parts:
            pl = p.lower()
            if pl in REGION_CODE_TO_TEXT:
                text_terms.append(REGION_CODE_TO_TEXT[pl])
            elif re.fullmatch(r"\d", pl):
                text_terms.append(REGION_CODE_TO_TEXT.get(pl, pl))
            else:
                text_terms.append(pl)
        if text_terms:
            reg_conds = []
            for term in text_terms:
                pat = f"%{term}%"
                reg_conds.append(Tender.delivery_address.ilike(pat))
                reg_conds.append(Tender.customer_address.ilike(pat))
                if hasattr(Tender, "region"):
                    reg_conds.append(Tender.region.ilike(pat))
            conditions.append(or_(*reg_conds))

    # 8. СТАТУСЫ — конвертируем коды сайта в статусы БД
    if statuses:
        st_list = [s.lower() for s in _split_simple(statuses)]
        mapped_statuses = []
        for s in st_list:
            mapped = STATUS_MAP.get(s, s)
            if mapped and mapped not in mapped_statuses:
                mapped_statuses.append(mapped)
        if mapped_statuses:
            conditions.append(Tender.status.in_(mapped_statuses))

    # 9. ТИПЫ ПРОЦЕДУР — конвертируем английские коды в русские подстроки
    if tender_types:
        tt_list = [t.lower() for t in _split_simple(tender_types)]
        tt_conds = []
        for t in tt_list:
            russian_term = PROC_TYPE_MAP.get(t)
            if russian_term:
                tt_conds.append(Tender.tender_type.ilike(f"%{russian_term}%"))
            elif t:
                tt_conds.append(Tender.tender_type.ilike(f"%{t}%"))
        if tt_conds:
            conditions.append(or_(*tt_conds))

    # 10. ИСТОЧНИКИ ФИНАНСИРОВАНИЯ
    if financing_sources:
        fs_list = [f.lower() for f in _split_simple(financing_sources)]
        if fs_list:
            fs_conds = []
            for f in fs_list:
                if f in ("budget", "гос", "государствен"):
                    fs_conds.append(Tender.financing_source.ilike("%государствен%"))
                    fs_conds.append(Tender.financing_source.ilike("%бюджет%"))
                elif f in ("own", "собствен"):
                    fs_conds.append(Tender.financing_source.ilike("%собствен%"))
                else:
                    fs_conds.append(Tender.financing_source.ilike(f"%{f}%"))
            conditions.append(or_(*fs_conds))

    # 11. Цены
    if min_amount is not None:
        conditions.append(Tender.amount >= min_amount)
    if max_amount is not None:
        conditions.append(Tender.amount <= max_amount)

    return conditions