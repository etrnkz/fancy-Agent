# Usage

[← Back to README](../README.md)

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | *(required)* | Google Gemini API key (prompted interactively if unset) |
| `GEMINI_MODEL` | `gemini-2.0-flash` | Primary Gemini model |
| `GEMINI_MODEL_FALLBACKS` | `gemini-2.0-flash, gemini-2.0-flash-lite, gemini-1.5-flash, gemini-1.5-pro` | Comma-separated fallback models on `quota=0` |
| `FANCY_AGENT_TIMEOUT` | `120` | Command execution timeout in seconds |

## Docker

```bash
docker build -t fancy-agent .
docker run -it --rm -e GEMINI_API_KEY="$GEMINI_API_KEY" fancy-agent
```

## Global Alias (Optional)

**Linux / macOS:**

```bash
alias agent="python /path/to/fancy-Agent/chat.py"
```

**Windows (PowerShell `$PROFILE`):**

```powershell
function agent { python "C:\path\to\fancy-Agent\chat.py" $args }
```
