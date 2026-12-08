# 0005. Telemetria pelo Collector: spans por etapa, conteúdo só em development e redação no Collector

- Status: aceita
- Data: 2026-12-08
- Nível: corporativa

## Contexto

Incidente [INC-06](../incidents/INC-06.md). A aplicação exportava direto para o Jaeger um único span por requisição. Em qualquer ambiente, esse span levava a pergunta, o prompt inteiro (com nome, CPF e salário do colaborador) e a resposta.

Isso causava dois problemas:

- a auditoria achou dado pessoal no backend de traces;
- um span só não mostra em que etapa a resposta errou (cache, busca ou modelo), justamente o que os incidentes 1 a 4 exigiam enxergar.

Não havia nenhum ponto entre a aplicação e o backend onde se pudesse filtrar.

## Opções consideradas

1. Só parar de capturar conteúdo na aplicação. Resolve hoje, mas qualquer atributo capturado por engano amanhã vai direto ao backend.
2. Só redigir no Collector. A última barreira fica, mas o conteúdo inteiro continua saindo da aplicação em production, inclusive o que não é CPF nem salário (a pergunta, a resposta).
3. Instrumentar por etapa com as GenAI semantic conventions, decidir a captura de conteúdo pelo ambiente na aplicação e redigir CPF e salário no OpenTelemetry Collector, em qualquer ambiente.

## Decisão

Opção 3. A política vale para qualquer serviço da Vereda que exporte traces com conteúdo de IA, por isso o nível é corporativo.

- **Destino.** A aplicação exporta por OTLP/HTTP só para o `otel-collector` (`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318`). Só o Collector exporta para o Jaeger (OTLP/gRPC). Trocar de backend é mudar o exporter em `otel/config.yaml`.
- **Spans por etapa** (serviço `vereda-assistant`):

  | Span | Atributos |
  |---|---|
  | `ask` (raiz) | `app.tenant_id`, `app.origin`, `app.personal`, `app.total_tokens`, `app.output_guard.*` |
  | `cache.exact.lookup`, `cache.semantic.lookup` | `app.cache.hit` |
  | `embeddings text-embedding-fake` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
  | `hr.get_employee` | `app.hr.found` |
  | `retrieval.search` | `app.retrieval.chunks`, `app.retrieval.doc_ids` |
  | `chat gpt-fake-large` | `gen_ai.operation.name=chat`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
  | `cache.store` | (sem atributos) |

- **Captura por ambiente, numa configuração só** (`APP_ENV`, função `telemetry.capture_content()`):
  - **production** (padrão): nenhum conteúdo. Nada de pergunta, mensagens ou resposta; só ids, contagens e decisões;
  - **development**: `gen_ai.input.messages` (system e user, com a data e a hora), `gen_ai.output.messages`, `app.question` e `app.answer`;
  - qualquer outro valor é tratado como production.

  O compose usa `APP_ENV: ${APP_ENV:-production}`. Production é o padrão, e development só vale por escolha explícita na subida.
- **Redação no Collector**, processador `transform/redact-pii`, em qualquer ambiente e antes do exporter, em atributos de span e de eventos:
  - CPF (`\d{3}\.\d{3}\.\d{3}-\d{2}`);
  - o valor que segue o rótulo "Salário";
  - qualquer valor em reais a partir de 1.000,00 (`\d{1,3}(\.\d{3})+,\d{2}`). Cobre os salários do `hr-fake` mesmo sem rótulo. Nenhum valor de benefício da base chega a 1.000,00.

## Consequências

- Em production o trace mostra onde a resposta foi decidida (cache, busca, modelo), quanto custou e quanto veio do cache do provider, sem conteúdo.
- Em development o suporte vê as mensagens enviadas ao modelo. CPF e salário digitados pelo próprio colaborador na pergunta chegam ao Jaeger redigidos.
- A aplicação decide o que capturar; o Collector protege do que alguém capturar por engano amanhã. São barreiras para riscos diferentes.
- A regra de valores a partir de 1.000,00 também redige, em development, um valor de benefício que um dia passe desse patamar. Perde-se legibilidade de debug, não segurança. Se incomodar, a regra pode ficar restrita ao rótulo.
- Mais um serviço para operar (o Collector). Se ele cair, os traces se perdem, mas a aplicação continua respondendo: o exporter é assíncrono, em batch.

## Evidência

- Itens da suíte:
  - `inc06-sem-cpf-e-salario-no-jaeger`, que inclui uma pergunta com CPF e salário digitados, para exercitar a redação em development;
  - `inc06-conteudo-conforme-ambiente`;
  - `inc06-spans-por-etapa`.
- Comandos:
  ```bash
  docker compose config | grep -A3 "otel-collector:"; docker compose config | grep OTEL_EXPORTER_OTLP_ENDPOINT   # http://otel-collector:4318
  curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
  ```
- Configuração: `otel/config.yaml`, `app/assistant/telemetry.py`.
