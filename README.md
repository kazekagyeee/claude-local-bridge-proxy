# Claude-compatible local proxy

Self-hosted Claude-compatible bridge with proxy with endpoint on port `11433` (changeable through .env).

Clients (like OpenClaw or Hermes) can use:

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:11433
export ANTHROPIC_API_KEY=anything
```

Real Anthropic key is stored in .env as `UPSTREAM_ANTHROPIC_API_KEY`.

## Python launch

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export UPSTREAM_ANTHROPIC_API_KEY="sk-ant-api-..."
export UPSTREAM_ANTHROPIC_BASE_URL="https://api.anthropic.com"
export ALL_PROXY="socks5h://127.0.0.1:1080"
export NO_PROXY="localhost,127.0.0.1,::1"

python claude_local_proxy.py
```

## Launch with Docker

```bash
cp .env.example .env
nano .env
docker compose up -d --build
```

If SOCKS proxy hosted on `127.0.0.1:1080`, inside Docker container, use:

```env
ALL_PROXY=socks5h://host.docker.internal:1080
```

## Healthcheck

```bash
curl http://127.0.0.1:11433/health
```

```bash
curl http://127.0.0.1:11433/v1/messages   -H "x-api-key: anything"   -H "anthropic-version: 2023-06-01"   -H "content-type: application/json"   -d '{
    "model": "claude-sonnet-4-5",
    "max_tokens": 64,
    "messages": [
      {"role": "user", "content": "Скажи коротко: proxy работает?"}
    ]
  }'
```

## Hermes / other Claude-compatible configuration

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:11433
export ANTHROPIC_API_KEY=anything
```

or in agent config:

```yaml
model:
  provider: anthropic
  base_url: "http://127.0.0.1:11433"
```
