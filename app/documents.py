import hashlib
from pathlib import Path

from pypdf import PdfReader

from .core import CleanText


def ReadPdf(path):
    path = Path(path)
    if path.suffix.lower() != ".pdf":
        raise ValueError("Требуется PDF")

    pages = [
        (f"стр. {index}", CleanText(page.extract_text() or ""))
        for index, page in enumerate(PdfReader(path).pages, 1)
    ]
    if not pages or any(not text for _, text in pages):
        raise ValueError("Пустая страница PDF: проверьте текстовый слой")

    return pages


def InspectPdfs(root=Path("/data")):
    root = Path(root)
    files = sorted(root.glob("*.pdf"))
    if not files:
        raise ValueError(f"Нет PDF: {root}")

    return [
        {
            "doc_id": path.name,
            "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "pages": [
                {"page": index, "characters": len(text)}
                for index, (_, text) in enumerate(ReadPdf(path), 1)
            ],
        }
        for path in files
    ]
