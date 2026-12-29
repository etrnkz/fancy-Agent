# fancy-agent

Interactive terminal assistant powered by Google Gemini (`google-genai`) and `rich`. Renders Markdown responses, detects shell commands, offers safe confirmation before running them, and suggests fixes on errors.

[Usage](./docs/usage.md) · [Dockerfile](./Dockerfile) · [Code](./chat.py)

## Features

- **Rich Markdown output** in the terminal.
- **Interactive command execution** for shell blocks (`powershell`, `bash`, `sh`, `cmd`) with explicit confirmation and timeouts.
- **AI error recovery** when a command fails (bounded retry depth).
- **OS-aware prompts** (PowerShell on Windows, Bash on Linux/macOS).
- **Model fallback** via `GEMINI_MODEL` and `GEMINI_MODEL_FALLBACKS`.

## Quick Start

```bash
git clone https://github.com/etrnkz/fancy-Agent.git
cd fancy-Agent
pip install -r requirements.txt
export GEMINI_API_KEY="your-api-key"   # PowerShell: $env:GEMINI_API_KEY="your-api-key"
python chat.py
```

## Contributors

- [Kenean Dita](https://github.com/KeneanDita/)
