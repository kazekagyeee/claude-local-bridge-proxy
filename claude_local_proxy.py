import os
import json
from typing import Dict, Optional

import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse


"""
Claude-compatible local proxy.

Client side:
    ANTHROPIC_BASE_URL=http://127.0.0.1:11433
    ANTHROPIC_API_KEY=anything-or-your-real-key

Proxy side:
    UPSTREAM_ANTHROPIC_API_KEY=sk-ant-api-...
    UPSTREAM_ANTHROPIC_BASE_URL=https://api.anthropic.com
    ALL_PROXY=socks5h://127.0.0.1:1080
"""


LISTEN_NAME = os.getenv("SERVICE_NAME", "claude-local-proxy")

UPSTREAM_ANTHROPIC_API_KEY = (
    os.getenv("UPSTREAM_ANTHROPIC_API_KEY")
    or os.getenv("ANTHROPIC_API_KEY")
    or os.getenv("ANTHROPIC_AUTH_TOKEN")
)

UPSTREAM_ANTHROPIC_BASE_URL = os.getenv(
    "UPSTREAM_ANTHROPIC_BASE_URL",
    "https://api.anthropic.com",
).rstrip("/")

ANTHROPIC_VERSION_DEFAULT = os.getenv("ANTHROPIC_VERSION", "2023-06-01")

BRIDGE_PORT = os.getenv("BRIDGE_PORT", "11433")

# Для SOCKS5H:
#   ALL_PROXY=socks5h://127.0.0.1:1080
# В Docker, если SOCKS на хосте:
#   ALL_PROXY=socks5h://host.docker.internal:1080
PROXY_URL = (
    os.getenv("ALL_PROXY")
    or os.getenv("HTTPS_PROXY")
    or os.getenv("HTTP_PROXY")
    or os.getenv("all_proxy")
    or os.getenv("https_proxy")
    or os.getenv("http_proxy")
)

# Не проксировать локальные адреса, чтобы не словить loop / странную маршрутизацию.
NO_PROXY = os.getenv("NO_PROXY", os.getenv("no_proxy", "localhost,127.0.0.1,::1"))


app = FastAPI(title=LISTEN_NAME)


def filtered_proxy_for_url(url: str) -> Optional[str]:
    """
    Минимальная поддержка NO_PROXY для localhost/127.0.0.1.
    httpx сам умеет trust_env, но здесь мы явно передаём proxy,
    поэтому фильтруем самые частые локальные адреса вручную.
    """
    if not PROXY_URL:
        return None

    no_proxy_items = [x.strip() for x in NO_PROXY.split(",") if x.strip()]
    local_markers = ("localhost", "127.0.0.1", "[::1]", "::1")

    if any(marker in url for marker in local_markers):
        if any(item in ("localhost", "127.0.0.1", "::1") for item in no_proxy_items):
            return None

    return PROXY_URL


def make_client(upstream_url: str) -> httpx.AsyncClient:
    proxy = filtered_proxy_for_url(upstream_url)

    kwargs = {
        "timeout": httpx.Timeout(300.0, connect=60.0),
        "follow_redirects": False,
    }

    if proxy:
        kwargs["proxy"] = proxy

    return httpx.AsyncClient(**kwargs)


def make_upstream_headers(request: Request) -> Dict[str, str]:
    """
    Принимаем Anthropic-compatible запрос от клиента, но upstream key берём из env.
    Это удобно: локальным клиентам можно ставить любой ANTHROPIC_API_KEY,
    реальный ключ остаётся только на proxy-сервере.
    """
    anthropic_version = (
        request.headers.get("anthropic-version")
        or ANTHROPIC_VERSION_DEFAULT
    )

    headers = {
        "x-api-key": UPSTREAM_ANTHROPIC_API_KEY or "",
        "anthropic-version": anthropic_version,
        "content-type": "application/json",
    }

    # Пробрасываем beta-заголовок, если клиент его использует.
    beta = request.headers.get("anthropic-beta")
    if beta:
        headers["anthropic-beta"] = beta

    return headers


def request_charset(request: Request) -> Optional[str]:
    content_type = request.headers.get("content-type", "")

    for part in content_type.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.lower() == "charset" and value:
            return value.strip("\"'")

    return None


async def read_json_body(request: Request) -> Dict:
    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(status_code=400, detail="Request body must be valid JSON")

    encodings = []
    charset = request_charset(request)
    if charset:
        encodings.append(charset)
    encodings.extend(["utf-8", "utf-8-sig", "cp1251"])

    seen = set()
    last_decode_error = None

    for encoding in encodings:
        encoding_key = encoding.lower()
        if encoding_key in seen:
            continue
        seen.add(encoding_key)

        try:
            body = json.loads(raw_body.decode(encoding))
        except LookupError:
            continue
        except UnicodeDecodeError as exc:
            last_decode_error = exc
            continue
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid JSON request body: {exc.msg}",
            ) from exc

        if not isinstance(body, dict):
            raise HTTPException(
                status_code=400,
                detail="Request JSON body must be an object",
            )

        return body

    detail = "Request body must be UTF-8 JSON"
    if last_decode_error:
        detail += "; cp1251 fallback also failed"
    raise HTTPException(status_code=400, detail=detail)


@app.get("/")
async def root():
    return {
        "status": "ok",
        "service": LISTEN_NAME,
        "claude_compatible_base_url": "http://127.0.0.1:11433",
        "upstream_base_url": UPSTREAM_ANTHROPIC_BASE_URL,
        "proxy_configured": bool(PROXY_URL),
        "no_proxy": NO_PROXY,
        "endpoints": [
            "POST /v1/messages",
            "GET /v1/models",
            "GET /health",
        ],
    }


@app.get("/health")
async def health():
    return {
        "ok": True,
        "upstream_base_url": UPSTREAM_ANTHROPIC_BASE_URL,
        "proxy_configured": bool(PROXY_URL),
    }


@app.get("/v1/models")
async def models():
    """
    У Anthropic models endpoint может отличаться по доступности.
    Для совместимости с клиентами отдаём локальный список.
    """
    return {
        "data": [
            {
                "type": "model",
                "id": os.getenv("DEFAULT_MODEL", "claude-sonnet-4-5"),
                "display_name": os.getenv("DEFAULT_MODEL", "claude-sonnet-4-5"),
                "created_at": "2026-01-01T00:00:00Z",
            }
        ],
        "has_more": False,
        "first_id": os.getenv("DEFAULT_MODEL", "claude-sonnet-4-5"),
        "last_id": os.getenv("DEFAULT_MODEL", "claude-sonnet-4-5"),
    }


@app.post("/v1/messages")
async def messages(request: Request):
    if not UPSTREAM_ANTHROPIC_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="Set UPSTREAM_ANTHROPIC_API_KEY or ANTHROPIC_API_KEY",
        )

    body = await read_json_body(request)
    upstream_url = f"{UPSTREAM_ANTHROPIC_BASE_URL}/v1/messages"
    headers = make_upstream_headers(request)

    stream_requested = bool(body.get("stream"))

    if not stream_requested:
        async with make_client(upstream_url) as client:
            resp = await client.post(upstream_url, headers=headers, json=body)

        content_type = resp.headers.get("content-type", "application/json")

        if "application/json" in content_type:
            try:
                return JSONResponse(
                    status_code=resp.status_code,
                    content=resp.json(),
                )
            except Exception:
                pass

        return JSONResponse(
            status_code=resp.status_code,
            content={
                "status_code": resp.status_code,
                "body": resp.text,
            },
        )

    async def stream_upstream():
        async with make_client(upstream_url) as client:
            async with client.stream(
                "POST",
                upstream_url,
                headers=headers,
                json=body,
            ) as resp:
                if resp.status_code >= 400:
                    raw = await resp.aread()
                    error_payload = {
                        "type": "error",
                        "error": {
                            "type": "upstream_error",
                            "message": raw.decode("utf-8", errors="replace"),
                        },
                    }
                    yield "event: error\n"
                    yield f"data: {json.dumps(error_payload, ensure_ascii=False)}\n\n"
                    return

                async for chunk in resp.aiter_bytes():
                    if chunk:
                        yield chunk

    return StreamingResponse(
        stream_upstream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def fallback(path: str):
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "type": "not_found",
                "message": f"Unsupported path: /{path}. This proxy currently supports /v1/messages.",
            }
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "claude_local_proxy:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", BRIDGE_PORT)),
        reload=False,
    )
