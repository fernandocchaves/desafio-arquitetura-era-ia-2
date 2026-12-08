# INC-01: colaborador da Boreal recebeu o benefício da Estrela

Relato: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
```

## Observado

```json
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

- O Bruno (tenant `boreal`) recebeu a resposta da Estrela com `origin: semantic_cache`. O modelo não foi chamado: `/admin/calls` não registra nenhuma chamada `answer` nova depois da pergunta dele.
- A busca de trechos não está envolvida, como o suporte verificou. A resposta veio do cache antes da busca.
- O mesmo acontece no sentido inverso: a Estrela recebe o vale-alimentação da Boreal.
  - Se a Ana repete exatamente a pergunta de um colaborador da Boreal, a resposta vem do cache exato.
  - Com outra redação, vem do cache semântico.

## Causa no código

Os dois caches ignoram a empresa.

- `app/assistant/cache.py`, linhas 15-16: a chave do cache exato é só a pergunta normalizada.
  ```python
  def exact_key(question: str) -> str:
      return hashlib.sha256(normalize(question).encode()).hexdigest()
  ```
- `app/assistant/cache.py`, linhas 35-45: o cache semântico busca o vizinho mais próximo em toda a tabela `semantic_cache`, sem filtro de empresa. A tabela nem tem coluna de tenant (`app/assistant/db.py`, tabela `semantic_cache`).
  ```sql
  SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache
  ORDER BY embedding <=> %s::vector LIMIT 1
  ```
- `app/assistant/main.py`, linhas 61 e 67: os dois caches são consultados antes de qualquer uso do `tenant_id`.

## Correção

[ADR-0001: Chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md). A empresa entra na chave do cache exato e no filtro do cache semântico.

## Itens da suíte

- `inc01-vr-boreal-depois-da-estrela` (`evals/incidents.jsonl`)
- `inc01-va-estrela-depois-da-boreal` (`evals/incidents.jsonl`)
- Não regressão, sem campo de incidente: `cache-mesma-empresa-reaproveita`, `cache-semantico-mesma-empresa` (`evals/regression.jsonl`)
