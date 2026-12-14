"""Only operator-supplied endpoints receive requests. Never log provider response bodies."""

import json
import math
import time
from collections.abc import Iterator
from threading import BoundedSemaphore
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


def call(cfg: Settings, kind: str, payload: dict) -> Iterator[dict]:
    url, model, headers = endpoint(cfg, kind)
    if not SLOTS.acquire(blocking=False):
        raise Problem(503, "model_busy", "模型服务繁忙，请稍后重试")
    start = time.monotonic()
    try:
        with (
            httpx.Client(
                timeout=cfg.kl_ai_timeout, trust_env=False, follow_redirects=False
            ) as client,
            client.stream(
                "POST",
                url,
                headers={**headers, "Accept-Encoding": "identity"},
                json={"model": model, **payload},
            ) as response,
        ):
            status = response.status_code
            if status in (401, 403):
                raise unavailable("模型鉴权失败，请检查服务端密钥及访问权限")
            if status in (402, 429):
                raise unavailable("模型额度不足或请求过于频繁，请稍后重试")
            if not response.is_success:
                raise unavailable(f"模型接口请求失败（HTTP {status}），请检查模型名称和请求参数")
            data = bytearray()
            total = 0
            for part in response.iter_bytes():
                total += len(part)
                if total > 6_000_000:
                    raise unavailable("模型响应超过大小限制")
                if time.monotonic() - start > cfg.kl_ai_timeout:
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
                raise unavailable("生成意外中断，请重试")
            yield json.loads(data)
    except httpx.TimeoutException:
        raise Problem(504, "model_timeout", "模型请求超时，请稍后重试或调整超时时间") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise unavailable("无法连接模型服务，请检查地址、证书和网络") from None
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


def complete(cfg: Settings, messages: list[dict]) -> Iterator[str]:
    try:
        for event in call(
            cfg,
            "llm",
            {
                "messages": messages,
                "stream": True,
                "temperature": cfg.kl_ai_temperature,
                "max_tokens": cfg.kl_ai_max_tokens,
            },
        ):
            if not event["choices"]:
                continue
            choice = event["choices"][0]
            if choice.get("finish_reason") in ("length", "content_filter"):
                raise unavailable("模型未完成回答，请缩小问题范围或检查生成限制")
            if part := choice["delta"].get("content"):
                if not isinstance(part, str):
                    raise unavailable()
                yield part
    except (TypeError, KeyError, IndexError, AttributeError):
        raise unavailable() from None
