import logging
from pathlib import Path

logger = logging.getLogger(__name__)
MAX_CHARS = 80000


def extract_text_from_file(file_path: str, file_type: str = "") -> str:
    """Извлекает текст из DOCX, XLSX и PDF для полнотекстового поиска и просмотра в карточке."""
    if not file_path or file_path.startswith("http"):
        return ""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return ""
    ext = (file_type or path.suffix.lstrip(".")).lower()

    try:
        if ext == "docx":
            import docx
            doc = docx.Document(str(path))
            parts = []
            for p in doc.paragraphs:
                if p.text and p.text.strip():
                    parts.append(p.text.strip())
            for tbl in doc.tables:
                for row in tbl.rows:
                    cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            return "\n".join(parts)[:MAX_CHARS]

        if ext in ("xlsx", "xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
            parts = []
            for sheet in wb.worksheets:
                parts.append(f"=== Лист: {sheet.title} ===")
                for row in sheet.iter_rows(values_only=True):
                    vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                    if vals:
                        parts.append(" | ".join(vals))
                    if sum(len(x) for x in parts) >= MAX_CHARS:
                        break
            wb.close()
            return "\n".join(parts)[:MAX_CHARS]

        if ext == "pdf":
            import fitz
            doc = fitz.open(str(path))
            parts = []
            for idx, page in enumerate(doc, 1):
                txt = page.get_text("text").strip()
                if txt:
                    parts.append(f"--- Стр. {idx} ---\n{txt}")
                if sum(len(x) for x in parts) >= MAX_CHARS:
                    break
            doc.close()
            return "\n".join(parts)[:MAX_CHARS]

    except Exception as e:
        logger.warning(f"Не удалось извлечь текст из {path.name}: {e}")

    return ""