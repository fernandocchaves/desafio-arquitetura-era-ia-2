# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=4"
```

## Observado

As duas chamadas `answer` aparecem em `/admin/calls`:

```json
{"task":"answer","input_tokens":1657,"cached_tokens":0,"output_tokens":35,"cost_usd":0.0044925,"duration_ms":1317}
{"task":"answer","input_tokens":1643,"cached_tokens":0,"output_tokens":41,"cost_usd":0.0045175,"duration_ms":1369}
```

- `cached_tokens` é 0 nas duas, embora cerca de 1.500 tokens de cada entrada (o system prompt) sejam idênticos entre as chamadas.
- O custo por chamada, de US$ 0,0045, bate com o relato. Pela tabela do Financeiro:
  - antes de 12/08: US$ 1,59 / 1.180 = US$ 0,00135 por chamada;
  - depois de 12/08: US$ 5,43 / 1.210 = US$ 0,00449 por chamada, ou seja, 3,3 vezes mais.
- A latência também subiu ("ficou um pouco mais lento"): o provider cobra 0,4 ms por token de entrada que não veio do cache.

## Causa no código

O cache de prompt do provider é por prefixo: qualquer caractere diferente no começo da entrada zera o aproveitamento. O `app/CHANGELOG.md` registra, em 2026-08-12 (a data em que o custo mudou), que "o assistente passa a receber a data e a hora atuais no início das instruções do modelo".

- `app/assistant/prompt.py`, linhas 66-68: o system prompt começa com um timestamp com precisão de microssegundos. Toda chamada tem um prefixo diferente a partir do 20º caractere, e o manual de cerca de 1.500 tokens, idêntico em todas as chamadas, deixa de ser aproveitado.
  ```python
  def system_prompt() -> str:
      now = datetime.now(BRT).isoformat()
      return f"Data e hora atual: {now}\n\n{MANUAL}"
  ```

## Correção

[ADR-0003: Estrutura do prompt para o cache do provider](../adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md). O conteúdo estável vem primeiro e o variável (data e hora, pergunta e contexto) por último. O modelo continua recebendo a data e a hora em toda chamada.

## Itens da suíte

- `inc04-prefixo-no-cache-do-provider` (`evals/incidents.jsonl`)
- A data e a hora no prompt são conferidas em development por `inc06-conteudo-conforme-ambiente`, que exige "Data e hora atual" nas mensagens do trace.
