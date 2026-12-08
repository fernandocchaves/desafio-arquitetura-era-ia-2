# 0003. Montar o prompt do estável para o variável, com a data e a hora no fim

- Status: aceita
- Data: 2026-12-08
- Nível: software

## Contexto

Incidente [INC-04](../incidents/INC-04.md). O cache de prompt do provider reaproveita o maior prefixo idêntico entre chamadas, desde que tenha pelo menos 1.024 tokens, em blocos de 128, por 5 minutos. O token lido do cache custa menos e não adiciona latência.

Em 12/08, a data e a hora atuais (com microssegundos) passaram a ser o começo do system prompt (`app/CHANGELOG.md`). A partir do 20º caractere, toda chamada ficou diferente, e o manual de cerca de 1.500 tokens, idêntico em todas, deixou de ser aproveitado:

- `cached_tokens` caiu para 0;
- o custo por chamada passou de US$ 0,00135 (US$ 1,59 / 1.180) para US$ 0,00449 (US$ 5,43 / 1.210), 3,3 vezes mais.

A feature continua obrigatória: o modelo recebe a data e a hora em toda chamada.

## Opções consideradas

1. Arredondar a data e a hora (por exemplo, para o dia). O prefixo ficaria estável por um dia, mas a feature pede data e hora atuais. Qualquer granularidade mais fina volta a quebrar o prefixo.
2. Tirar a data e a hora do system prompt e colocá-las na mensagem do usuário. Funciona, mas espalha o conteúdo variável por duas mensagens.
3. Ordenar o prompt do mais estável para o menos estável: o manual primeiro, a data e a hora no fim do system prompt, e depois a mensagem do usuário com a pergunta e o contexto.

## Decisão

Opção 3. A regra de montagem passa a ser "estável primeiro, variável por último". O `system_prompt()` devolve `MANUAL + "Data e hora atual: ..."`. Nada que varie por chamada pode aparecer antes do fim do `MANUAL`.

A conta: o manual tem 5.759 caracteres, cerca de 1.440 tokens pela regra do provider (caracteres / 4). Os primeiros 1.408 tokens (11 blocos de 128) são idênticos em toda chamada e ficam acima do mínimo de 1.024.

## Consequências

- A segunda chamada `answer` seguida lê 1.408 tokens do cache e custa US$ 0,001347, contra US$ 0,0045 sem o cache. É o patamar anterior a 12/08 (US$ 0,00135 por chamada). A latência também cai, de cerca de 1.350 ms para cerca de 800 ms no provider-fake.
- O modelo continua recebendo a data e a hora em toda chamada, agora no fim do system prompt.
- Quem editar o prompt precisa preservar a regra. A docstring de `system_prompt()` a registra, e o item `inc04-prefixo-no-cache-do-provider` reprova no gate se alguém puser conteúdo variável no começo de novo.
- Uma mudança no texto do manual invalida o cache de prompt por até 5 minutos. Esperado e barato.

## Evidência

- Itens da suíte: `inc04-prefixo-no-cache-do-provider`. A data e a hora presentes no prompt são verificadas por `inc06-conteudo-conforme-ambiente` em `development`.
- Pela borda:
  ```bash
  curl -s -X POST localhost:8090/admin/reset
  ask tok-daniela "Qual a operadora do plano de saúde?"
  ask tok-daniela "As férias coletivas são descontadas do saldo?"
  curl -s "localhost:8090/admin/calls?last=10"   # chamada answer mais recente com cached_tokens >= 1024
  ```
- No Jaeger, o span `chat gpt-fake-large` mostra `gen_ai.usage.cache_read.input_tokens`.
