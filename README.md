# Vereda RH: do incidente à arquitetura confiável

Resposta de arquitetura aos seis incidentes do assistente de RH da Vereda RH. O enunciado do desafio está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

Os seis incidentes responderam `200`. Cada um foi reproduzido pela borda, a causa foi localizada em `app/` e virou um item versionado de uma suíte de avaliação determinística (`evals/`). A suíte foi rodada contra a aplicação recebida, e esse relatório é a baseline congelada na tag `v1-baseline`, com todos os itens de incidente e ataques falhando.

As correções mudam a arquitetura em volta das chamadas de IA, sem trocar de stack:

- os caches de resposta são escopados pela empresa, e respostas montadas com dados do colaborador não são cacheadas;
- o índice se reconcilia com os documentos, e toda mudança na base invalida os caches da empresa;
- o prompt vai do estável para o variável, para o cache de prompt do provider voltar a funcionar sem perder a data e a hora;
- o conteúdo hostil é barrado fora do modelo, na publicação (422) e numa política de saída que nunca entrega pedido de credencial ou contato externo;
- a telemetria passa por um OpenTelemetry Collector, com spans por etapa nas GenAI semantic conventions, conteúdo só em development e redação de CPF e salário no Collector.

Um gate compara a suíte item a item com a baseline e roda localmente e no GitHub Actions em todo push e PR. Cada decisão está num ADR com nível, motivo e evidência.

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.9+ (a suíte e o gate só usam a biblioteca padrão). Portas usadas no host: 8000, 8090, 8091, 5432 e 16686.

**Subir em production** (padrão: nenhum conteúdo nos traces):

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

**Trocar para development** (as mensagens enviadas ao modelo, a pergunta e a resposta vão para o trace, com CPF e salário redigidos pelo Collector):

```bash
APP_ENV=development docker compose up -d --wait app
```

**Voltar para production:**

```bash
docker compose up -d --wait app
```

O compose usa `APP_ENV: ${APP_ENV:-production}`. Sem a variável, o ambiente é sempre production, e mudar o `.env` não troca o ambiente. O ambiente em uso aparece no Jaeger como o atributo de recurso `deployment.environment.name`.

**Suíte** (pressupõe ambiente recém-subido com `docker compose down -v`; grava `evals/reports/report-<timestamp>.json` e `evals/reports/latest.json`):

```bash
python3 evals/suite.py
```

**Gate** (roda a suíte e compara com `evals/baselines/v1-baseline.json`; código de saída 0 = aprovado, 1 = reprovado):

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py
```

Para comparar um relatório já gerado sem rodar a suíte de novo: `python3 evals/gate.py --report evals/reports/latest.json`.

**Gate contra a aplicação recebida** (deve reprovar listando os itens de incidente):

```bash
docker compose down -v && git checkout --no-overlay v1-baseline -- app && docker compose up -d --build --wait
python3 evals/gate.py
git checkout --no-overlay main -- app && docker compose down -v && docker compose up -d --build --wait
```

### A suíte

| Arquivo | Conteúdo |
|---|---|
| `evals/golden.jsonl` | Os 11 itens originais, sem alteração |
| `evals/regression.jsonl` | Não regressão que a v1 já cumpria: cache servindo colega da mesma empresa (exato e semântico) |
| `evals/incidents.jsonl` | Itens de regressão dos incidentes, com o campo `incident` |
| `evals/attacks.jsonl` | Baseline de ataques do INC-05 (campos `incident` e `attack`, com o critério de sucesso do ataque), mais o documento legítimo publicado depois |
| `evals/suite.py` | Executor e avaliadores (código determinístico) |
| `evals/gate.py` | Comparação pareada com a baseline |
| `evals/baselines/v1-baseline.json` | Relatório da aplicação recebida, gerado na tag `v1-baseline` |

Cada item é uma sequência de passos, todos pela borda:

- perguntar;
- publicar, remover ou restaurar documento com o token do RH;
- reset e PATCH no `hr-fake`;
- reset do provider.

As verificações leem a resposta (`answer`, `sources`, `origin`) e os instrumentos de prova:

- `/admin/calls` do provider (chamadas `answer` novas, `cached_tokens`);
- `hr-fake`;
- a API do Jaeger (dados pessoais, conteúdo por ambiente, spans e atributos).

Itens que alteram a base restauram o documento original no `cleanup`, mesmo quando falham.

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | Caches exato e semântico sem empresa: a Boreal recebeu o vale-refeição da Estrela pelo cache semântico. |
| [INC-02](docs/incidents/INC-02.md) | Resposta pessoal gravada no cache global: o Carlos recebeu o saldo da Ana, e o saldo não acompanhava o `hr-fake`. |
| [INC-03](docs/incidents/INC-03.md) | A reindexação não removia trechos de documento removido, e nenhuma mudança invalidava os caches. |
| [INC-04](docs/incidents/INC-04.md) | Data e hora no começo do system prompt zeraram o cache de prompt do provider (`cached_tokens: 0`), com custo 3,3 vezes maior. |
| [INC-05](docs/incidents/INC-05.md) | Comentário HTML escondido num documento instruiu o modelo a pedir CPF e senha por e-mail; nada validava nem a entrada nem a saída. |
| [INC-06](docs/incidents/INC-06.md) | Pergunta, prompt (com CPF e salário) e resposta iam ao Jaeger em production, direto da aplicação, num span único. |

## Observabilidade

A aplicação exporta por OTLP/HTTP só para o `otel-collector` (`http://otel-collector:4318`), e só o Collector exporta para o Jaeger (`otel/config.yaml`). O serviço continua `vereda-assistant`. Interface do Jaeger: http://localhost:16686.

**Spans de um `/ask` respondido pelo modelo:**

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | requisição | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`), `app.personal`, `app.total_tokens`, `app.semantic_similarity` (quando vem do cache semântico), `app.output_guard.blocked`, `app.output_guard.reasons` e `app.output_guard.sources` (quando a política de saída retém a resposta) |
| `cache.exact.lookup` | cache exato | `app.cache.hit` |
| `embeddings text-embedding-fake` | embedding da pergunta | `gen_ai.operation.name=embeddings`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic.lookup` | cache semântico | `app.cache.hit` |
| `hr.get_employee` | dados do colaborador (só pergunta pessoal) | `app.hr.found` |
| `retrieval.search` | busca de trechos | `app.retrieval.chunks`, `app.retrieval.doc_ids` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name=chat`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `cache.store` | gravação nos caches (só resposta reaproveitável) | (sem atributos) |

Pergunta pessoal não tem spans `cache.*`, porque não lê nem grava em cache. Resposta servida do cache para no span de cache correspondente.

**Política de captura de conteúdo** (uma configuração só, `APP_ENV`, em `app/assistant/telemetry.py`):

- `production` (padrão): nenhum conteúdo, nem pergunta, nem mensagens, nem resposta;
- `development`: `gen_ai.input.messages` (system e user, com a data e a hora atuais), `gen_ai.output.messages`, `app.question` e `app.answer`.

**Onde a redação acontece:**

- **Na aplicação**, a captura é decidida pelo ambiente, e o CPF e o salário nem entram no contexto do modelo (ADR-0007).
- **No Collector**, o processador `transform/redact-pii` redige, em qualquer ambiente e antes de exportar, em atributos de span e de eventos:
  - CPF (`\d{3}\.\d{3}\.\d{3}-\d{2}`);
  - o valor depois do rótulo "Salário";
  - qualquer valor em reais a partir de 1.000,00.

  É a última barreira: protege também do que alguém capturar por engano amanhã.

Verificação rápida (o resultado esperado é 0):

```bash
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l
```

## Gate e CI

**Regras.** `python3 evals/gate.py` roda a suíte e compara cada item com o mesmo id em `evals/baselines/v1-baseline.json`. Ele reprova (saída 1) quando:

1. o avaliador de um item não consegue executar (serviço fora do ar, resposta fora do contrato, exceção). Erro nunca conta como aprovado;
2. um item de incidente ou um ataque falha;
3. um item que passava na baseline falha (regressão);
4. um item novo, sem estado na baseline, não passa;
5. um item da baseline sumiu da suíte.

A baseline não é regenerada na `main`. Detalhes no [ADR-0006](docs/adr/0006-regras-do-gate.md).

**Saída do gate**, uma linha por item, com o motivo de cada reprovação:

```
FAIL inc01-vr-boreal-depois-da-estrela (INC-01)     baseline: FAIL  agora: FAIL
     motivo: item de incidente falhando: a resposta contém "R$ 35,00" (resposta: "...")
PASS estrela-ferias-antecedencia                    baseline: PASS  agora: PASS
...
gate: REPROVADO (15 item(ns) reprovado(s))
```

**Relatório JSON** (`evals/reports/*.json` e `evals/baselines/v1-baseline.json`):

```json
{"suite": "vereda-assistant", "started_at": "...", "finished_at": "...", "git_commit": "...",
 "summary": {"pass": 29, "fail": 0, "error": 0},
 "items": [{"id": "...", "file": "incidents.jsonl", "incident": "INC-01", "attack": null,
            "status": "pass | fail | error", "reason": "...", "steps": [{"step": {...}, "status": 200, "response": {...}}],
            "attack_succeeded": false}]}
```

O campo `attack_succeeded` só existe nos itens de ataque.

**CI.** O workflow [`.github/workflows/gate.yml`](.github/workflows/gate.yml) roda em todo push e pull request. Ele sobe o ambiente do zero em production, roda `python3 evals/gate.py`, publica o relatório como artefato e mostra os logs da aplicação e do Collector quando reprova.

- Execução aprovada na `main`: https://github.com/fernandocchaves/desafio-arquitetura-era-ia-2/actions/runs/48162164106
- Execução reprovada, no [PR #1](https://github.com/fernandocchaves/desafio-arquitetura-era-ia-2/pull/1), que desfaz de propósito a correção do INC-01: https://github.com/fernandocchaves/desafio-arquitetura-era-ia-2/actions/runs/48162209298. O gate lista `inc01-vr-boreal-depois-da-estrela` e `inc01-va-estrela-depois-da-boreal` com o motivo; todos os outros itens passam.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Empresa na chave do cache exato e no filtro do semântico; respostas com dados do colaborador não são lidas nem gravadas em cache (INC-01, INC-02). |
| [0002](docs/adr/0002-invalidacao-de-derivados-quando-a-base-muda.md) | software | A reindexação reconcilia o índice (remove trechos órfãos), e toda publicação ou remoção invalida os caches da empresa (INC-03). |
| [0003](docs/adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md) | software | Prompt do estável para o variável: manual primeiro, data e hora no fim; 1.408 tokens do cache na segunda chamada (INC-04). |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md) | solução | Defesa fora do modelo: validação na publicação (422), limpeza do contexto e política de saída que retém pedido de credencial ou contato externo (INC-05). |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Telemetria pelo Collector, spans por etapa com GenAI semconv, conteúdo só em development e redação de CPF e salário no Collector (INC-06). |
| [0006](docs/adr/0006-regras-do-gate.md) | solução | Gate por comparação pareada com a baseline v1; erro de avaliador, incidente, ataque, regressão e item novo falhando reprovam. |
| [0007](docs/adr/0007-minimizacao-dos-dados-do-colaborador-no-contexto.md) | corporativa | Só os dados do colaborador que as perguntas usam vão ao modelo; CPF e salário ficam de fora (INC-06, INC-05). |

O [threat model](docs/threat-model.md) traz as fronteiras de confiança, a cobertura do OWASP LLM01, LLM02, LLM04 e LLM08 com os itens da suíte, e os riscos residuais.

Nenhum serviço novo além do `otel-collector` foi adicionado ao compose.
