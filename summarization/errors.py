"""Sanitized task exceptions; never attach source/provider exception messages."""
HTTP_STATUS = {
    "UPLOAD_TIMEOUT": 408,
    "UNSUPPORTED_FILE_TYPE": 415, "FILE_TOO_LARGE": 413, "EMPTY_DOCUMENT": 422,
    "DOCUMENT_PARSE_FAILED": 422, "OCR_REQUIRED": 422, "UNSUPPORTED_DOCUMENT_TYPE": 422,
    "DECISION_NOT_FOUND": 422, "DOCUMENT_LIMIT_EXCEEDED": 422,
    "SUMMARY_GENERATION_FAILED": 502, "LLM_UNAVAILABLE": 503, "LLM_TIMEOUT": 504,
}


class SummaryError(Exception):
    def __init__(self, code: str, *, diagnostics: dict | None = None):
        if code not in HTTP_STATUS:
            raise ValueError("Unknown summary error code")
        self.code = code
        self.http_status = HTTP_STATUS[code]
        # Counters, batch IDs and issue codes only; never source, prompt or model text.
        self.diagnostics = dict(diagnostics or {})
        super().__init__(code)
