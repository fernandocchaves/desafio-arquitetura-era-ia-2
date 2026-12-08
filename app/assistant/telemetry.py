"""Traces da aplicação, exportados por OTLP/HTTP para o OpenTelemetry Collector (ADR-0005).

- Um span por etapa do /ask (cache, embedding, busca, RH, modelo), com as GenAI semantic conventions
  no span da chamada ao modelo.
- Conteúdo (pergunta, mensagens enviadas ao modelo, resposta) só é gravado em development.
  Em production nenhum span recebe conteúdo. A redação de CPF e salário no Collector vale em qualquer
  ambiente, como segunda barreira.
"""

import json

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from . import config


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


tracer = trace.get_tracer("assistant")


def capture_content() -> bool:
    """Conteúdo nos spans só em development; qualquer outro valor de APP_ENV é tratado como production."""
    return config.APP_ENV == "development"


def set_content(span: trace.Span, key: str, value) -> None:
    if not capture_content():
        return
    span.set_attribute(key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))


def record_chat_usage(span: trace.Span, model: str, body: dict) -> None:
    usage = body.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    span.set_attribute("gen_ai.response.model", body.get("model") or model)
    span.set_attribute("gen_ai.usage.input_tokens", int(usage.get("prompt_tokens") or 0))
    span.set_attribute("gen_ai.usage.output_tokens", int(usage.get("completion_tokens") or 0))
    span.set_attribute("gen_ai.usage.cache_read.input_tokens", int(details.get("cached_tokens") or 0))
