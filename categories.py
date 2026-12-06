"""categories.py - SATU sumber peta ekstensi -> kategori.

Dipakai oleh tools.py (Jalur A), content_organizer.py (Jalur B), integrated.py
(sistem terpadu), dan dashboard.py. Ubah peta di sini saja.
"""
from pathlib import Path

REVIEW_FOLDER = "Perlu Ditinjau"
OTHERS = "Others"

EXT_MAP = {
    "Documents": {".txt", ".md", ".pdf", ".doc", ".docx", ".ppt", ".pptx", ".rtf", ".odt"},
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff", ".heic", ".ico"},
    "Videos": {
        ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".wmv", ".flv",
        ".mpeg", ".mpg", ".3gp", ".m2ts", ".vob", ".ogv",
        ".hevc", ".hvc", ".h265", ".h264",
    },
    "Audio": {
        ".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".oga", ".opus",
        ".wma", ".aiff", ".aif", ".alac", ".mid", ".midi", ".amr",
    },
    # .ipynb sebelumnya Code di tools.py tetapi Others di content_organizer.py; kini Code di semua jalur.
    "Code": {".py", ".js", ".ts", ".tsx", ".mts", ".cts", ".jsx", ".java", ".c", ".cpp", ".h",
             ".html", ".css", ".ipynb"},
    "Data": {".csv", ".tsv", ".xlsx", ".xls", ".json", ".xml"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"},
}

CATEGORIES = tuple(EXT_MAP) + (OTHERS,)

# Dokumen yang isinya bisa diekstrak lalu diklasifikasi LLM (lihat content_organizer.extract_text).
CONTENT_EXTS = {".txt", ".md", ".pdf", ".docx"}


def ext_category(path: str | Path) -> str:
    """Kategori berdasarkan ekstensi (aturan tetap, tanpa LLM)."""
    ext = Path(path).suffix.lower()
    for folder, exts in EXT_MAP.items():
        if ext in exts:
            return folder
    return OTHERS


def is_content_file(path: str | Path) -> bool:
    return Path(path).suffix.lower() in CONTENT_EXTS
