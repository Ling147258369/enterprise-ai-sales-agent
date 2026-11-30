from app.ai.tracing import span
import json
import logging
from hashlib import sha256
from time import monotonic
from urllib.parse import urlsplit

import httpx2
import numpy as np
from langchain_openai import ChatOpenAI
from langsmith import tracing_context
from openai import APITimeoutError, AuthenticationError, OpenAI, RateLimitError

from app.core.exceptions import DomainError, fail

logger = logging.getLogger("uvicorn.error.crm")
PROVIDERS = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
}


def endpoint(provider, url):
    url = url or PROVIDERS.get(provider, "")
    try:
        parts = urlsplit(url)
    except ValueError:
        fail(503, "MODEL_CONFIG_INVALID", "请检查后端设置的模型服务地址")
    loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if (parts.scheme != "https" and not (parts.scheme == "http" and loopback)
            or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment):
        fail(503, "MODEL_CONFIG_INVALID", "请检查后端设置的模型服务地址")
    return url


def normalized_vectors(values, count, dimension):
    try:
        vectors = np.asarray(values, dtype=np.float64)
        if vectors.shape != (count, dimension) or not np.isfinite(vectors).all():
            raise ValueError()
        with np.errstate(over="ignore", invalid="ignore"):
            norms = np.linalg.norm(vectors, axis=1)
        if not np.isfinite(norms).all() or np.any(norms <= 0):
            raise ValueError()
        return (vectors / norms[:, None]).astype("<f4")
    except (TypeError, ValueError, OverflowError):
        fail(502, "EMBEDDING_INVALID", "向量数量、维度或数值与配置不符")


def provider_error(exc):
    if isinstance(exc, (APITimeoutError, TimeoutError, httpx2.TimeoutException)):
        fail(504, "MODEL_TIMEOUT", "模型调用超时，请重试")
    if isinstance(exc, RateLimitError):
        fail(503, "MODEL_RATE_LIMITED", "模型服务暂时限流，请稍后重试")
    if isinstance(exc, AuthenticationError):
        fail(503, "MODEL_AUTH_FAILED", "模型服务认证失败，请联系管理员")
    fail(502, "MODEL_FAILED", "模型服务请求失败，请联系管理员或稍后重试")


class Models:
    def __init__(self, settings):
        self.cfg = settings
        self.usage = {}
        self.call_ms = 0

    deadline = None

    def configured(self, capability):
        return all(getattr(self.cfg, f"{capability}_{field}") for field in ("provider", "model")) and bool(
            getattr(self.cfg, f"{capability}_api_key").get_secret_value()
        )

    def _options(self, capability):
        if not self.configured(capability):
            fail(503, "MODEL_NOT_CONFIGURED", "请由管理员在后端配置所需的模型")
        remaining = self.deadline - monotonic() if self.deadline is not None else self.cfg.llm_timeout_seconds
        if remaining <= 0:
            fail(504, "AGENT_TIMEOUT", "智能体执行超时，请重试")
        return {
            "model": getattr(self.cfg, f"{capability}_model"),
            "api_key": getattr(self.cfg, f"{capability}_api_key"),
            "base_url": endpoint(getattr(self.cfg, f"{capability}_provider"),
                                 getattr(self.cfg, f"{capability}_base_url")),
            "timeout": min(self.cfg.llm_timeout_seconds, remaining),
            "max_retries": 0,
        }

    @property
    def embedding_profile(self):
        options = self._options("embedding")
        profile = [self.cfg.embedding_provider, options["base_url"], options["model"],
                   self.cfg.embedding_dimension, self.cfg.embedding_send_dimension, self.cfg.embedding_revision]
        return sha256(json.dumps(profile).encode()).hexdigest()

    def _record(self, capability, started, usage=None):
        elapsed = round((monotonic() - started) * 1000)
        self.call_ms += elapsed
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            value = (usage or {}).get(key)
            if isinstance(value, int):
                self.usage[key] = self.usage.get(key, 0) + value
        logger.info("ai_model_call capability=%s duration_ms=%d", capability, elapsed)

    def _http_client(self):
        return httpx2.Client(follow_redirects=False)

    def chat(self, system, content, *, structured=False, max_tokens=1280):
        # Bound input conservatively in bytes for providers without a local tokenizer.
        if len(system.encode()) + len(content.encode()) + max_tokens + 256 > self.cfg.llm_context_tokens:
            fail(422, "CONTEXT_LIMIT", "输入或证据超出模型上下文配置，请缩小问题范围")
        options = self._options("llm")
        started = monotonic()
        usage = None
        with span("llm", "chat", model_provider=self.cfg.llm_provider, model_name=self.cfg.llm_model) as trace:
            try:
                with tracing_context(enabled=False), self._http_client() as client:
                    token_parameter = self.cfg.llm_max_tokens_parameter
                    if token_parameter == "auto":
                        token_parameter = "max_completion_tokens" if self.cfg.llm_provider == "openai" else "max_tokens"
                    extra_body = {"max_tokens": max_tokens} if token_parameter == "max_tokens" else {}
                    if self.cfg.llm_enable_thinking is not None:
                        extra_body["enable_thinking"] = self.cfg.llm_enable_thinking
                    model = ChatOpenAI(
                        **options, use_responses_api=False, stream_usage=self.cfg.llm_stream_usage, http_client=client,
                        http_socket_options=(), extra_body=extra_body or None,
                        max_tokens=max_tokens if token_parameter == "max_completion_tokens" else None,
                    )
                    if structured and self.cfg.llm_json_mode:
                        model = model.bind(response_format={"type": "json_object"})
                    messages = [("system", system), ("human", content)]
                    for part in model.stream(messages):
                        if monotonic() - started > options["timeout"]:
                            raise TimeoutError()
                        if part.usage_metadata:
                            usage = part.usage_metadata
                        if isinstance(part.content, str) and part.content:
                            yield part.content
            except DomainError:
                raise
            except Exception as exc:
                provider_error(exc)
            finally:
                trace.update(usage_source="provider" if usage else "unavailable", usage=dict(usage or {}))
                self._record("chat", started, usage)

    def embed(self, values):
        options = self._options("embedding")
        if any(len(value.encode()) > self.cfg.embedding_context_tokens for value in values):
            fail(422, "EMBEDDING_CONTEXT_LIMIT", "文本超出向量模型上下文配置")
        started = monotonic()
        with span("embedding", "embed", model_provider=self.cfg.embedding_provider,
                  model_name=self.cfg.embedding_model, usage_source="unavailable") as trace:
            try:
                with tracing_context(enabled=False), self._http_client() as client:
                    model = options.pop("model")
                    options["api_key"] = options["api_key"].get_secret_value()
                    sdk = OpenAI(**options, http_client=client)
                    dimensions = {"dimensions": self.cfg.embedding_dimension} if self.cfg.embedding_send_dimension else {}
                    response = sdk.embeddings.create(input=values, model=model, **dimensions)
                    usage = getattr(response, "usage", None)
                    total = getattr(usage, "total_tokens", None)
                    if isinstance(total, int):
                        trace.update(usage_source="provider", usage={"total_tokens": total})
                return normalized_vectors([item.embedding for item in response.data], len(values),
                                          self.cfg.embedding_dimension)
            except DomainError:
                raise
            except Exception as exc:
                provider_error(exc)
            finally:
                self._record("embedding", started)
