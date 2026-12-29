import os
import platform
import re
import subprocess
import time
from getpass import getpass
from random import choice

from rich.box import ROUNDED
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm

try:
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types
except ImportError:  # pragma: no cover - optional at import time for tests
    genai = None
    genai_errors = None
    types = None

DEFAULT_MODEL = (os.environ.get("GEMINI_MODEL") or "").strip() or "gemini-2.0-flash"
MAX_FIX_DEPTH = 3

SHELL_LANGS = {"powershell", "pwsh", "ps1", "bash", "sh", "shell", "zsh", "cmd", "bat", "dos"}


def get_command_timeout() -> int:
    raw = (os.environ.get("FANCY_AGENT_TIMEOUT") or "120").strip()
    try:
        val = int(raw)
        return val if val > 0 else 120
    except ValueError:
        return 120

WELCOME_MESSAGES = [
    "Welcome to your friendly neighborhood terminal wizard! ✨",
    "Ready to make your computer do tricks? Let's play! 🎩",
    "Your wish is my command (literally)! 🧞",
    "Warning: May cause excessive productivity ⚡",
]

ERROR_MESSAGES = [
    "Oopsie-daisy! Something went kaboom 💥",
    "My bad! Let me fix that for you 🤦",
    "Well that didn't go as planned... 🤔",
    "I swear this worked on my machine! 🤪",
]

SUCCESS_MESSAGES = [
    "Nailed it! 🎯",
    "Look at you, you tech wizard! 🧙",
    "Success! High five! 🙌",
    "Everything's coming up Milhouse! 🌈",
]

console = Console()

_client = None
_chat_session = None
_model_name = DEFAULT_MODEL
_model_notice: str | None = None
_last_fallback_attempts: list[str] = []


def is_windows() -> bool:
    return os.name == "nt" or platform.system().lower() == "windows"


def preferred_lang() -> str:
    return "powershell" if is_windows() else "bash"


def build_system_prompt() -> str:
    if is_windows():
        shell_guidance = (
            "The user is on Windows.\n"
            "- Use PowerShell commands in fenced code blocks labeled `powershell`.\n"
            "- Avoid Linux-only tools (apt, brew, sed, awk, grep) unless the user asks for WSL."
        )
    else:
        shell_guidance = (
            f"The user is on {platform.system() or 'Unix'}.\n"
            "- Use Bash commands in fenced code blocks labeled `bash`."
        )

    return (
        "You are a concise, witty terminal CLI assistant.\n\n"
        f"{shell_guidance}\n\n"
        "Guidelines:\n"
        "- Break operations into clear, actionable steps with exact commands.\n"
        "- Briefly explain each command and expected output when helpful.\n"
        "- On errors, suggest the exact fix command."
    )


def parse_fallback_models() -> list[str]:
    raw = (os.environ.get("GEMINI_MODEL_FALLBACKS") or "").strip()
    candidates = (
        [m.strip() for m in raw.split(",") if m.strip()]
        if raw
        else [
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
            "gemini-1.5-flash",
            "gemini-1.5-pro",
        ]
    )
    return list(dict.fromkeys(candidates))


def get_api_key() -> str:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if api_key:
        return api_key

    try:
        api_key = (getpass("Enter GEMINI_API_KEY (input hidden): ") or "").strip()
    except (EOFError, OSError):
        api_key = ""

    if not api_key:
        raise SystemExit(
            "Missing GEMINI_API_KEY. Set it with: export GEMINI_API_KEY='...' "
            "(PowerShell: $env:GEMINI_API_KEY='...')."
        )

    os.environ["GEMINI_API_KEY"] = api_key
    return api_key


def _get_chat_session():
    global _client, _chat_session
    if _chat_session is not None:
        return _chat_session

    if genai is None or types is None:
        raise RuntimeError("Missing dependency: install google-genai (pip install -r requirements.txt)")

    if _client is None:
        _client = genai.Client(api_key=get_api_key())

    _chat_session = _client.chats.create(
        model=_model_name,
        config=types.GenerateContentConfig(system_instruction=build_system_prompt()),
    )
    return _chat_session


def _reset_chat_session():
    global _client, _chat_session
    _chat_session = None
    _client = None


def _set_model_name(model_name: str, reason: str | None = None, notify: bool = True):
    global _model_name, _model_notice
    clean = (model_name or "").strip()
    if not clean or clean == _model_name:
        return
    _model_name = clean
    if notify:
        _model_notice = f"Switched model to '{_model_name}'" + (f" ({reason})" if reason else "")


def send_message(text: str):
    """Send a message with one closed-client retry and quota=0 model fallback."""
    global _last_fallback_attempts, _model_notice
    try:
        return _get_chat_session().send_message(text)
    except Exception as exc:
        is_client_err = genai_errors is not None and isinstance(exc, genai_errors.ClientError)
        if is_client_err:
            lower = str(exc).lower()
            if "resource_exhausted" in lower and re.search(r"limit:\s*0\b", lower):
                current = _model_name
                _last_fallback_attempts = [current]
                switched = False
                try:
                    for candidate in parse_fallback_models():
                        if candidate == current:
                            continue
                        try:
                            _last_fallback_attempts.append(candidate)
                            _set_model_name(candidate, reason="fallback", notify=False)
                            _reset_chat_session()
                            res = _get_chat_session().send_message(text)
                            _model_notice = f"Switched model to '{candidate}' (fallback)"
                            switched = True
                            return res
                        except genai_errors.ClientError as fb_exc:
                            fb_lower = str(fb_exc).lower()
                            if any(k in fb_lower for k in ("resource_exhausted", "quota", "not_found", "404")):
                                continue
                            raise
                finally:
                    if not switched:
                        _set_model_name(current, notify=False)
                        _model_notice = None
                        _reset_chat_session()
            raise
        if isinstance(exc, RuntimeError):
            msg = str(exc).lower()
            if "client has been closed" in msg or "cannot send a request" in msg:
                _reset_chat_session()
                return _get_chat_session().send_message(text)
        raise


def extract_code_blocks(text: str, shell_only: bool = True) -> list[tuple[str, str]]:
    """Extract fenced code blocks as (language, content) tuples."""
    if not text:
        return []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    pattern = re.compile(
        r"^[ \t]*```(?P<lang>[\w+-]*)[ \t]*\n(?P<body>.*?)(?:^[ \t]*```[ \t]*$|(?<![`])```[ \t]*$)",
        re.DOTALL | re.MULTILINE,
    )
    blocks: list[tuple[str, str]] = []
    for match in pattern.finditer(normalized):
        lang = (match.group("lang") or "").strip().lower()
        body = match.group("body").strip()
        if not body:
            continue
        if shell_only and lang not in SHELL_LANGS:
            continue
        blocks.append((lang, body))
    return blocks


def run_command(cmd: str, lang: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    effective_timeout = timeout if (timeout is not None and timeout > 0) else get_command_timeout()
    lang = (lang or preferred_lang()).lower()
    if is_windows():
        if lang in ("cmd", "bat", "dos"):
            argv = ["cmd.exe", "/c", cmd]
        else:
            argv = ["powershell", "-NoProfile", "-Command", cmd]
    elif lang in ("powershell", "pwsh", "ps1"):
        argv = ["pwsh", "-NoProfile", "-Command", cmd]
    else:
        argv = ["bash", "-lc", cmd]

    return subprocess.run(
        argv,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=effective_timeout,
    )


def get_fix_suggestion(failed_cmd: str, error_msg: str) -> str:
    prompt = (
        f"The command:\n{failed_cmd}\n"
        f"Failed with this error:\n{error_msg}\n\n"
        "Please:\n"
        "1. Explain why it failed in simple terms\n"
        "2. Provide a corrected command\n"
        "3. Add a funny metaphor\n"
        "4. Keep each section under 3 lines"
    )
    try:
        return send_message(prompt).text or ""
    except Exception:
        return "My brain seems to be offline. Maybe try again? 🤖💤"


def execute_blocks(blocks: list[tuple[str, str]], depth: int = 0):
    for lang, cmd in blocks:
        lang = (lang or preferred_lang()).lower()
        console.print(f"\n[bold violet]Found this command ({escape(lang)}):[/] [steel_blue1]'{escape(cmd)}'[/]")

        try:
            confirmed = Confirm.ask("[bold]Wanna give it a whirl?[/]", default=False)
        except (EOFError, KeyboardInterrupt):
            console.print("[dim]Skipped.[/dim]")
            return

        if not confirmed:
            continue

        timeout = get_command_timeout()
        try:
            console.print("[dim]Working my magic...[/dim]")
            result = run_command(cmd, lang, timeout=timeout)
            console.print(f"[green]{choice(SUCCESS_MESSAGES)}[/green]")
            if result.stdout:
                console.print(result.stdout, markup=False)
        except subprocess.TimeoutExpired:
            console.print(f"[red]Command timed out after {timeout}s.[/red]")
        except OSError as exc:
            console.print(f"[red]Could not run command: {escape(str(exc))}[/red]")
        except subprocess.CalledProcessError as exc:
            err_text = exc.stderr or exc.stdout or str(exc)
            console.print(f"[red]{choice(ERROR_MESSAGES)}[/red]")
            console.print(err_text, markup=False)

            if depth >= MAX_FIX_DEPTH:
                console.print("[dim]Reached max auto-fix attempts.[/dim]")
                continue

            console.print("\n[bold]Asking my robot overlords for help...[/bold]")
            solution = get_fix_suggestion(cmd, err_text)
            width = max(40, min(console.size.width - 4, 100))
            console.print(
                Panel(
                    Markdown(solution),
                    title="[pink1]AI Rescue Squad[/]",
                    border_style="yellow",
                    box=ROUNDED,
                    padding=(1, 2),
                    width=width,
                )
            )
            new_commands = extract_code_blocks(solution)
            if new_commands:
                try:
                    retry = Confirm.ask("[bold]Try the suggested fix?[/]", default=False)
                except (EOFError, KeyboardInterrupt):
                    console.print("[dim]Skipped.[/dim]")
                    return
                if retry:
                    execute_blocks(new_commands, depth=depth + 1)


def render_response(response_text: str):
    text = response_text or ""
    blocks = extract_code_blocks(text)
    width = max(40, min(console.size.width - 4, 100))
    console.print(
        Panel(
            Markdown(text),
            title="✨ Results ✨",
            border_style="green",
            box=ROUNDED,
            padding=(1, 2),
            width=width,
        )
    )
    if blocks:
        execute_blocks(blocks)


def handle_prompt(prompt: str, allow_retry: bool = True):
    global _model_notice
    try:
        response_text = send_message(prompt).text or ""
    except SystemExit as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise
    except Exception as exc:
        if genai_errors is not None and isinstance(exc, genai_errors.ClientError):
            msg = str(exc)
            lower = msg.lower()
            if "resource_exhausted" in lower or "quota" in lower or "rate" in lower:
                if re.search(r"limit:\s*0\b", lower):
                    console.print("[red]Gemini quota appears to be 0 for this model/key.[/red]")
                    if _last_fallback_attempts:
                        console.print("[dim]Tried models: " + escape(", ".join(_last_fallback_attempts)) + "[/dim]")
                    console.print("[dim]Set a different model via GEMINI_MODEL or GEMINI_MODEL_FALLBACKS.[/dim]")
                    return

                match = re.search(r"retry in\s+(\d+(?:\.\d+)?)s", lower)
                if match and allow_retry:
                    delay = min(max(float(match.group(1)), 1.0), 30.0)
                    console.print(f"[yellow]Rate limited. Waiting {delay:.1f}s then retrying once...[/yellow]")
                    time.sleep(delay)
                    handle_prompt(prompt, allow_retry=False)
                    return

            console.print("[red]Gemini API error[/red]")
            console.print(f"[dim]{escape(msg)}[/dim]")
            return

        console.print("[red]My internet hamster fell off the wheel! 🐹[/red]")
        console.print(f"[dim]{escape(type(exc).__name__)}: {escape(str(exc))}[/dim]")
        return

    if _model_notice:
        console.print(f"[yellow]{escape(_model_notice)}[/yellow]")
        _model_notice = None
    render_response(response_text)


def main():
    console.print(
        Panel.fit(
            choice(WELCOME_MESSAGES),
            title="[bold purple]Magic Terminal Buddy[/]",
            border_style="purple",
            subtitle="Type 'exit' when you're done playing",
        )
    )

    while True:
        try:
            prompt = console.input("\n[bold cyan]Your wish: [/] ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[yellow]Catch you on the flip side! 👋[/yellow]")
            break

        if not prompt:
            continue
        if prompt.lower() in ("exit", "quit", "bye"):
            console.print("[yellow]Catch you on the flip side! 👋[/yellow]")
            break
        handle_prompt(prompt)


# Backwards-compatible alias
chat_ = main

if __name__ == "__main__":
    main()
