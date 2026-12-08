# INC-03: benefício revogado continua sendo oferecido

Relato: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"               # pergunta já feita
ask tok-ana "Como funciona o auxílio academia da empresa?"       # pergunta nova
docker compose exec -T postgres psql -U vereda -c "select doc_id, count(*) from chunks where tenant_id='estrela' group by 1"
```

## Observado

```json
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"exact_cache"}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
```

```
      doc_id      | count
------------------+-------
 auxilio-academia |     2      <- trechos do documento removido continuam no índice
 ferias           |     4
 ...
```

O incidente tem duas metades:

- A pergunta já feita veio do cache (`exact_cache`).
- A pergunta nova chegou ao modelo (`origin: model`), e mesmo assim o modelo citou o documento removido, porque os trechos dele continuam na tabela `chunks`.
- O mesmo vale para uma versão alterada de um documento:
  - o índice troca os trechos, porque o `doc_hash` mudou;
  - as respostas já guardadas em cache continuam com o valor antigo. O `home-office` da Boreal, publicado com R$ 200,00, continua respondendo R$ 150,00 para a pergunta já feita.

## Causa no código

- `app/assistant/knowledge.py`, linhas 78-102 (`reindex`): só percorre os documentos que existem em `documents`. Um documento removido não aparece na consulta, e os trechos dele nunca são apagados. O resumo da reindexação nem o menciona.
  ```python
  documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
  ...
  for doc_id, title, content, doc_hash in documents:   # trechos de doc_id fora desta lista ficam para sempre
  ```
- `app/assistant/main.py` (rotas `POST` e `DELETE /admin/documents`): publicar ou remover um documento não invalida as respostas derivadas dele nos caches `answer_cache` e `semantic_cache`.

## Correção

[ADR-0002: Invalidação de derivados quando a base muda](../adr/0002-invalidacao-de-derivados-quando-a-base-muda.md). A reindexação remove os trechos órfãos, e toda mudança na base de uma empresa invalida os caches de resposta dela.

## Itens da suíte

- `inc03-auxilio-academia-revogado` (`evals/incidents.jsonl`)
- `inc03-home-office-versao-nova` (`evals/incidents.jsonl`)
