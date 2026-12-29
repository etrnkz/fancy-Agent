"""Unit tests for fancy-agent."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat  # noqa: E402


def test_extract_code_blocks_filters_shell_only():
    text = (
        "Here:\n"
        "```powershell\nGet-ChildItem\n```\n"
        "```python\nprint('hi')\n```\n"
        "```bash\r\nls -la\r\n```\n"
        "```\nkey: value\n```\n"
        "```json\n{\"a\": 1}\n```\n"
    )
    blocks = chat.extract_code_blocks(text)
    assert blocks == [
        ("powershell", "Get-ChildItem"),
        ("bash", "ls -la"),
    ]
    assert len(chat.extract_code_blocks(text, shell_only=False)) == 5


def test_extract_code_blocks_empty_and_no_trailing_newline():
    assert chat.extract_code_blocks("") == []
    assert chat.extract_code_blocks("```bash\necho ok```") == [("bash", "echo ok")]


def test_parse_fallback_models_from_env(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL_FALLBACKS", "m1, m2 , , m3")
    assert chat.parse_fallback_models() == ["m1", "m2", "m3"]
    monkeypatch.delenv("GEMINI_MODEL_FALLBACKS")
    assert "gemini-2.0-flash" in chat.parse_fallback_models()


def test_get_command_timeout_validation(monkeypatch):
    monkeypatch.setenv("FANCY_AGENT_TIMEOUT", "notanumber")
    assert chat.get_command_timeout() == 120
    monkeypatch.setenv("FANCY_AGENT_TIMEOUT", "-5")
    assert chat.get_command_timeout() == 120
    monkeypatch.setenv("FANCY_AGENT_TIMEOUT", "30")
    assert chat.get_command_timeout() == 30


def test_build_system_prompt_matches_os():
    with patch.object(chat, "is_windows", return_value=True):
        assert "PowerShell" in chat.build_system_prompt()
    with patch.object(chat, "is_windows", return_value=False):
        assert "Bash" in chat.build_system_prompt()


def test_get_api_key_from_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "  test-key  ")
    assert chat.get_api_key() == "test-key"


def test_get_api_key_missing_exits(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with patch.object(chat, "getpass", return_value=""):
        with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
            chat.get_api_key()


def test_run_command_timeout():
    with pytest.raises(subprocess.TimeoutExpired):
        chat.run_command("Start-Sleep -Seconds 5" if chat.is_windows() else "sleep 5", chat.preferred_lang(), timeout=1)


def test_execute_blocks_respects_declined_confirm():
    with patch.object(chat.Confirm, "ask", return_value=False), patch.object(
        chat, "run_command"
    ) as mock_run:
        chat.execute_blocks([("bash", "echo danger")])
        mock_run.assert_not_called()


def test_rich_markup_in_errors_does_not_crash():
    with patch.object(chat, "send_message", side_effect=RuntimeError("[/dim] [broken")):
        chat.handle_prompt("hi")


def test_main_handles_eof():
    with patch.object(chat.console, "input", side_effect=EOFError):
        chat.main()


def test_parse_fallback_models_deduplicates(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL_FALLBACKS", "m1, m1, m2, m1")
    assert chat.parse_fallback_models() == ["m1", "m2"]


def test_extract_code_blocks_ignores_inline_triple_backticks():
    md = '```bash\necho "```"\necho after\n```'
    assert chat.extract_code_blocks(md) == [("bash", 'echo "```"\necho after')]


def test_execute_blocks_handles_eof_and_oserror():
    with patch.object(chat.Confirm, "ask", side_effect=EOFError):
        chat.execute_blocks([("bash", "echo hi")])
    with patch.object(chat.Confirm, "ask", return_value=True), patch.object(
        chat, "run_command", side_effect=PermissionError("denied")
    ):
        chat.execute_blocks([("bash", "echo hi")])


def test_fallback_clears_notice_on_total_failure():
    class FakeClientError(Exception):
        pass

    class FakeErrors:
        ClientError = FakeClientError

    orig_model = chat._model_name
    orig_notice = chat._model_notice
    try:
        chat._model_name = "primary-model"
        chat._model_notice = None
        fake_session = type("S", (), {"send_message": lambda self, t: (_ for _ in ()).throw(FakeClientError("RESOURCE_EXHAUSTED limit:0"))})()
        with patch.object(chat, "genai_errors", FakeErrors), patch.object(
            chat, "_get_chat_session", return_value=fake_session
        ), patch.object(chat, "parse_fallback_models", return_value=["fb1", "fb2"]):
            with pytest.raises(FakeClientError):
                chat.send_message("hi")
            assert chat._model_name == "primary-model"
            assert chat._model_notice is None
    finally:
        chat._model_name = orig_model
        chat._model_notice = orig_notice
