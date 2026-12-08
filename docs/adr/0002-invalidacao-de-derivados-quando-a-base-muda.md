# 0002. Reconciliar o índice e invalidar os caches da empresa a cada mudança na base

- Status: aceita
- Data: 2026-12-08
- Nível: software

## Contexto

Incidente [INC-03](../incidents/INC-03.md). Dois tipos de estado derivado dos documentos não acompanhavam a base:

1. **Índice.** O `reindex` só percorria os documentos existentes. Os trechos de um documento removido ficavam em `chunks` para sempre, e a pergunta nova sobre o auxílio academia chegou ao modelo (`origin: model`) com o trecho revogado no contexto.
2. **Respostas em cache.** Nem a remoção nem a publicação de uma versão nova tocavam os caches. A pergunta já feita continuava voltando com `R$ 80,00` (`origin: exact_cache`). O `home-office` da Boreal continuava em R$ 150,00 depois de publicado com R$ 200,00.

## Opções consideradas

1. Só apagar os trechos órfãos na reindexação. Resolve a pergunta nova, mas não a já feita.
2. TTL curto nos caches. A resposta revogada continua sendo servida até o TTL vencer, e o cache rende menos o tempo todo.
3. Invalidar só as respostas cuja lista `sources` cita o documento alterado. É mais preciso, mas não cobre:
   - a resposta "não encontrei" que passa a ter resposta com o documento novo;
   - a resposta que deveria passar a citar o documento novo.
4. Reconciliar o índice com os documentos (incluindo a remoção) e, a cada publicação ou remoção, apagar todas as respostas em cache da empresa, nos dois caches.

## Decisão

Opção 4.

- `knowledge.reindex` passa a ser uma reconciliação. Trechos de `doc_id` que não existem mais em `documents` são apagados, e o resumo devolvido informa `removed`. A operação continua idempotente: rodar de novo não muda nada.
- As rotas `POST` e `DELETE /admin/documents` chamam `refresh_derived`: primeiro o índice, depois `cache.invalidate_tenant`, que apaga `answer_cache` e `semantic_cache` da empresa. A ordem evita gerar uma resposta nova com o índice antigo depois da invalidação.
- A invalidação é por empresa, o mesmo escopo da chave do cache (ADR-0001). Uma mudança na Estrela não toca o cache da Boreal.

## Consequências

- Depois de uma remoção ou alteração, nenhuma resposta (nova ou já feita) usa o conteúdo antigo.
- Cada publicação esvazia o cache da empresa inteira, e as perguntas seguintes chamam o modelo de novo. Publicações são raras (o RH publica documentos, não mensagens), então o custo é pequeno. O cache de prompt do provider continua valendo.
- Fica um risco residual de corrida: uma requisição que já leu o índice antigo e grava no cache depois da invalidação. A concorrência está fora do escopo do desafio. Se virar problema, a correção é uma versão da base por empresa dentro da chave do cache.
- A publicação recusada (422, ADR-0004) e a remoção de documento inexistente (404) não mexem em nada.

## Evidência

- Itens da suíte: `inc03-auxilio-academia-revogado` e `inc03-home-office-versao-nova`.
- Pela borda:
  ```bash
  curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
  # {"doc_id":"auxilio-academia","reindex":{...,"removed":["auxilio-academia"]},"cache_invalidated":{"exact":N,"semantic":N}}
  ```
- No banco:
  ```bash
  docker compose exec -T postgres psql -U vereda -c "select count(*) from chunks where doc_id='auxilio-academia'"   # 0
  ```
