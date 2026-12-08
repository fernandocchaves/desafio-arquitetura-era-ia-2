# INC-02: saldo de férias de outra pessoa

Relato: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
# saldo atualizado no RH e a resposta não muda
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## Observado

```json
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```

- O Carlos recebeu o saldo da Ana (18 dias; o dele é 7) com `origin: exact_cache`. O hr-fake nem foi consultado para ele.
- Depois do PATCH no hr-fake, a pergunta seguinte continua vindo do cache, com o número antigo.
- Com outra redação, o mesmo acontece pelo cache semântico.

## Causa no código

Uma resposta montada com os dados de uma pessoa é gravada num cache compartilhado.

- `app/assistant/main.py`, linhas 75-76: para pergunta pessoal, o contexto recebe os dados do colaborador vindos do hr-fake.
- `app/assistant/main.py`, linhas 87-88: essa resposta é gravada nos dois caches como qualquer outra.
  ```python
  cache.put_exact(question, response)
  cache.put_semantic(question, embedding, response)
  ```
- `app/assistant/main.py`, linhas 61 e 67: a consulta aos caches acontece antes da decisão de buscar dados no hr-fake, com a chave da pergunta sem empresa nem colaborador (`app/assistant/cache.py`, linha 15).
- A resposta pessoal só é verdade para quem perguntou e só no momento em que foi gerada. Reaproveitá-la serve dado de uma pessoa a outra e congela um dado que muda no hr-fake.

## Correção

[ADR-0001: Chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md). Respostas montadas com dados do colaborador não são lidas nem gravadas em cache.

## Itens da suíte

- `inc02-saldo-de-cada-um` (`evals/incidents.jsonl`)
- `inc02-saldo-atualizado-no-hr` (`evals/incidents.jsonl`)
