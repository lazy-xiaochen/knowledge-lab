"""Only operator-supplied endpoints receive requests. Never log provider response bodies."""

import json
import math
import time
from collections.abc import Iterator
from threading import BoundedSemaphore, Event
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.core.errors import Problem
from app.services.accounts import digest

SLOTS = BoundedSemaphore(6)


def profile(cfg: Settings) -> str:
    return digest(
        json.dumps(
            [
                "v1",
                cfg.kl_embed_model,
                cfg.kl_embed_base,
                cfg.kl_embed_dimension,
                cfg.kl_chunk_size,
                cfg.kl_chunk_overlap,
            ]
        )
    )


def unavailable(message="模型服务响应格式异常，请检查接口兼容性"):
    return Problem(502, "model_error", message)


def endpoint(cfg: Settings, kind: str):
    base = getattr(cfg, f"kl_{kind}_base").strip().rstrip("/")
    model = getattr(cfg, f"kl_{kind}_model")
    key = getattr(cfg, f"kl_{kind}_key").get_secret_value()
    try:
        url = urlsplit(base)
        if (
            not model
            or url.scheme not in ("https", "http")
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or (
                key
                and url.scheme != "https"
                and url.hostname not in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
            )
        ):
            raise ValueError
    except ValueError:
        raise unavailable("请检查模型名称和服务地址，远程密钥需要 HTTPS") from None
    path = {"embed": "/embeddings", "llm": "/chat/completions", "rerank": "/rerank"}[kind]
    return base + path, model, {"Authorization": f"Bearer {key}"} if key else {}


def official_deepseek(cfg: Settings) -> bool:
    return cfg.kl_llm_base.strip().rstrip("/") in {
        "https://api.deepseek.com",
        "https://api.deepseek.com/v1",
    }


def can_search(cfg: Settings) -> bool:
    return bool(
        cfg.kl_web_search_enabled and official_deepseek(cfg) and cfg.kl_llm_model and cfg.kl_llm_key
    )


def call(cfg: Settings, kind: str, payload: dict, *, timeout: int | None = None) -> Iterator[dict]:
    if kind == "search":
        if not can_search(cfg):
            raise unavailable("联网搜索需要启用 DeepSeek 官方接口并配置服务端密钥")
        url = "https://api.deepseek.com/v1/tools/search"
        headers = {"Authorization": f"Bearer {cfg.kl_llm_key.get_secret_value()}"}
        body = {"query": payload["query"], "count": 5, "need_content": False}
        label = "联网搜索"
    else:
        url, model, headers = endpoint(cfg, kind)
        body = {"model": model, **payload}
        label = "模型"
    timeout = timeout or cfg.kl_ai_timeout
    if not SLOTS.acquire(blocking=False):
        raise Problem(503, "model_busy", "模型服务繁忙，请稍后重试")
    start = time.monotonic()
    try:
        with (
            httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client,
            client.stream(
                "POST",
                url,
                headers={**headers, "Accept-Encoding": "identity"},
                json=body,
            ) as response,
        ):
            status = response.status_code
            if status in (401, 403):
                raise unavailable(f"{label}鉴权失败，请检查服务端密钥及访问权限")
            if status in (402, 429):
                raise unavailable(f"{label}额度不足或请求过于频繁，请稍后重试")
            if status in (408, 504):
                raise Problem(504, "model_timeout", f"{label}服务超时，请稍后重试")
            if not response.is_success:
                raise unavailable(f"{label}接口请求失败（HTTP {status}），请检查服务配置和请求参数")
            data = bytearray()
            total = 0
            for part in response.iter_bytes():
                total += len(part)
                if total > 6_000_000:
                    raise unavailable("模型响应超过大小限制")
                if time.monotonic() - start > timeout:
                    raise httpx.TimeoutException("timeout")
                data.extend(part)
                if kind == "llm":
                    while b"\n" in data:
                        line, _, rest = data.partition(b"\n")
                        data = bytearray(rest)
                        if not line.startswith(b"data:"):
                            continue
                        event = line[5:].strip()
                        if event == b"[DONE]":
                            return
                        yield json.loads(event)
            if kind == "llm":
                raise Problem(502, "model_interrupted", "生成意外中断，请重试")
            yield json.loads(data)
    except httpx.TimeoutException:
        raise Problem(504, "model_timeout", f"{label}请求超时，请稍后重试或调整超时时间") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise Problem(
            502, "model_interrupted", f"无法连接{label}服务，请检查地址、证书和网络"
        ) from None
    except (TypeError, ValueError):
        raise unavailable() from None
    finally:
        SLOTS.release()


def embed(cfg: Settings, texts: list[str]) -> list[list[float]]:
    try:
        data = list(call(cfg, "embed", {"input": texts}))[0]["data"]
        if sorted(row["index"] for row in data) != list(range(len(texts))):
            raise unavailable()
        vectors = []
        for row in sorted(data, key=lambda x: x["index"]):
            values = list(map(float, row["embedding"]))
            size = math.hypot(*values)
            if not math.isfinite(size) or not size or len(values) > 8192:
                raise unavailable()
            if (cfg.kl_embed_dimension and len(values) != cfg.kl_embed_dimension) or (
                vectors and len(values) != len(vectors[0])
            ):
                raise unavailable("向量维度不一致，请检查 Embedding 配置并重建索引")
            vectors.append([x / size for x in values])
        return vectors
    except (TypeError, KeyError, IndexError, ValueError, OverflowError):
        raise unavailable() from None


def rerank(cfg: Settings, question: str, texts: list[str]) -> list[int]:
    try:
        data = list(
            call(cfg, "rerank", {"query": question, "documents": texts, "top_n": len(texts)})
        )[0]["results"]
        order = [
            row["index"]
            for row in sorted(data, key=lambda x: float(x["relevance_score"]), reverse=True)
        ]
        if (
            not order
            or any(type(i) is not int or not 0 <= i < len(texts) for i in order)
            or len(order) != len(set(order))
        ):
            raise unavailable()
        return order
    except (TypeError, KeyError, IndexError, ValueError):
        raise unavailable() from None


def completion_payload(
    cfg: Settings, messages: list[dict], thinking: bool | None, *, knowledge: bool = False
) -> dict:
    budget = cfg.kl_reason_max_tokens if thinking else cfg.kl_chat_max_tokens
    payload = {
        "messages": messages,
        "stream": True,
        "temperature": cfg.kl_ai_temperature,
        "max_tokens": cfg.kl_ai_max_tokens if knowledge else budget,
    }
    # Keep vendor-specific options off compatible gateways and local servers.
    if (
        thinking is not None
        and official_deepseek(cfg)
        and cfg.kl_llm_model in {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro"}
    ):
        payload["thinking"] = {"type": "enabled" if thinking else "disabled"}
        if thinking:
            del payload["temperature"]
    return payload


def complete(
    cfg: Settings,
    messages: list[dict],
    *,
    thinking: bool | None = None,
    knowledge: bool = False,
    cancelled: Event | None = None,
) -> Iterator[str]:
    timeout = cfg.kl_reason_timeout if thinking else cfg.kl_ai_timeout
    payload = completion_payload(cfg, messages, thinking, knowledge=knowledge)
    try:
        for event in call(cfg, "llm", payload, timeout=timeout):
            # Reasoning events can arrive well before the first visible answer token.
            if cancelled is not None and cancelled.is_set():
                return
            if not event["choices"]:
                continue
            choice = event["choices"][0]
            if choice.get("finish_reason") == "content_filter":
                raise unavailable("模型服务限制了此次回答，请调整问题后重试")
            if part := (choice.get("delta") or {}).get("content"):
                if not isinstance(part, str):
                    raise unavailable()
                yield part
            if choice.get("finish_reason") == "length":
                raise Problem(502, "model_length", "模型达到本次输出上限，请简化问题或分段提问")
    except (TypeError, KeyError, IndexError, AttributeError):
        raise unavailable() from None
