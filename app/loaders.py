import io
from pathlib import Path
from docx import Document
from pypdf import PdfReader

def load(name, data):
    """Return [(label, text)]. PDFs are split by page so citations show page numbers."""
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        pages = PdfReader(io.BytesIO(data)).pages
        out = [(f"{name} p.{i}", p.extract_text() or "") for i, p in enumerate(pages, 1)]
    elif ext == ".docx":  # paragraphs only; tables are skipped
        out = [(name, "\n\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs))]
    elif ext in (".txt", ".md"):
        out = [(name, data.decode("utf-8", errors="ignore"))]
    else:
        raise ValueError("Use PDF, DOCX, TXT or MD")
    return [(n, t.replace("\x00", "")) for n, t in out if t.strip()]
