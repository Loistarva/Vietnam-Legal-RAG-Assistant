from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from frontend import api_client
from test.frontend.test_streamlit_app import APP_PATH


@pytest.mark.req("FR7.2-AC7")
def test_keep_server_id_until_new_conversation(monkeypatch):
    sid = "s_" + "a" * 32
    ask = Mock(return_value={"session_id": sid, "status": "SUCCESS", "answer": "Xin chào"})
    monkeypatch.setattr(api_client, "ask", ask)
    app = AppTest.from_file(str(APP_PATH)).run()
    app.radio[0].set_value("API").run()
    for i in range(2):
        app.chat_input[0].set_value("Xin chào").run()
        assert ask.call_args.kwargs.get("session_id") == (sid if i else None)
        assert app.session_state["session_id"] == sid
    next(button for button in app.button if button.label == "Cuộc trò chuyện mới").click().run()
    assert app.session_state["messages"] == []
    app.chat_input[0].set_value("Xin chào").run()
    assert "session_id" not in ask.call_args.kwargs
    assert not app.exception
