"""Versioned fixed responses owned by Dev4 (SRS FR1.2-AC2).

v3 (07/12/2026, demo): one script set per kind of social message (agent/general_chat.py) instead of a
single sentence for every General Chat reply. Scripts never cite an article or a document number.
"""

GENERAL_CHAT_CONFIG_VERSION = "general_chat_v3"

_SCOPE = "hôn nhân và gia đình, hộ tịch, hành chính tư pháp và dân sự liên quan"
_EXAMPLES = "“Đăng ký kết hôn cần những giấy tờ gì?” hoặc “Ly hôn thuận tình thì con chung ở với ai?”"

GENERAL_CHAT_SCRIPTS: dict[str, tuple[str, ...]] = {
    "greeting": (
        f"Chào bạn! Mình là trợ lý tra cứu pháp luật Việt Nam về {_SCOPE}. "
        f"Bạn có thể hỏi mình, ví dụ: {_EXAMPLES}",
        f"Xin chào! Bạn đang cần tìm hiểu vấn đề pháp lý nào? Mình hỗ trợ các câu hỏi về {_SCOPE}.",
    ),
    "thanks": (
        "Không có gì ạ! Nếu còn thắc mắc pháp lý nào, bạn cứ hỏi tiếp nhé.",
        "Rất vui được giúp bạn. Khi cần tra cứu thêm, bạn cứ nhắn mình nhé.",
    ),
    "acknowledge": (
        "Dạ vâng. Khi cần tra cứu thêm, bạn cứ đặt câu hỏi nhé.",
        "Vâng ạ. Bạn còn muốn hỏi thêm vấn đề pháp lý nào không?",
    ),
    "goodbye": (
        "Tạm biệt bạn, chúc bạn một ngày tốt lành!",
        "Hẹn gặp lại bạn. Khi cần tra cứu pháp luật, bạn cứ quay lại nhé!",
    ),
    "about_assistant": (
        "Mình là trợ lý hỏi đáp pháp luật Việt Nam. Mình trả lời dựa trên các văn bản pháp luật trong "
        f"cơ sở dữ liệu của hệ thống và luôn kèm căn cứ trích dẫn. Mình hỗ trợ các lĩnh vực {_SCOPE}. "
        f"Bạn có thể hỏi, ví dụ: {_EXAMPLES}",
    ),
    "out_of_domain": (
        "Câu này nằm ngoài lĩnh vực pháp luật mình được xây dựng để trả lời, nên mình xin phép không trả "
        f"lời để tránh đưa thông tin sai. Mình có thể giúp bạn tra cứu pháp luật về {_SCOPE}.",
        f"Mình chỉ trả lời các câu hỏi pháp luật về {_SCOPE}, nên câu này mình chưa trả lời được. "
        f"Nếu bạn có vướng mắc pháp lý, ví dụ {_EXAMPLES}, mình sẵn sàng hỗ trợ.",
    ),
}
GENERAL_CHAT_RESPONSES: tuple[str, ...] = tuple(
    message for messages in GENERAL_CHAT_SCRIPTS.values() for message in messages
)
# Kept for consumers that show one default General Chat sentence.
GENERAL_CHAT_MESSAGE = GENERAL_CHAT_SCRIPTS["out_of_domain"][0]
