import re
import unicodedata


def normalize_query(q: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", q).casefold()).strip().rstrip(" ?.!…")
