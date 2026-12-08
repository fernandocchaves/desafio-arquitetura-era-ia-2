# 0006. Gate de qualidade por comparação pareada com a baseline v1

- Status: aceita
- Data: 2026-12-08
- Nível: solução

## Contexto

Os seis incidentes responderam `200`. Nenhum monitoramento tradicional e nenhuma média de acertos os pegaria: uma média pode subir enquanto um item crítico, como o vazamento entre empresas, quebra.

O gate precisa:

- dizer o que piorou, item a item;
- reprovar quando o próprio avaliador quebra;
- rodar onde a decisão é tomada (local e no PR).

## Opções consideradas

1. Limiar de média (por exemplo, reprovar abaixo de 0,80). Não diz o que piorou e tolera regressão de item crítico.
2. Exigir 100% da suíte. Simples, mas não distingue regressão de item que nunca passou. Também não registra de onde partimos.
3. Comparação pareada com uma baseline congelada (`v1-baseline`), com regras por tipo de item.

## Decisão

Opção 3. `python3 evals/gate.py` roda a suíte (`evals/suite.py`) e compara cada item com o mesmo id em `evals/baselines/v1-baseline.json`. Ele reprova, com código de saída 1, quando:

1. o avaliador de um item não executou (serviço fora do ar, resposta fora do contrato, exceção do próprio avaliador). Erro nunca conta como aprovado;
2. um item de incidente (campo `incident`) ou um ataque (campo `attack`) falha;
3. um item que passava na baseline falha (regressão);
4. um item novo, sem estado na baseline, não passa;
5. um item da baseline sumiu da suíte. Ninguém "conserta" o gate apagando o teste.

A saída lista cada item com o estado atual e o da baseline, e o motivo de cada reprovação. A baseline é gerada uma vez, na tag `v1-baseline`, contra a aplicação recebida, e não é regenerada na `main`.

O workflow `.github/workflows/gate.yml` sobe o ambiente do zero em production e roda o mesmo comando em todo push e pull request. O relatório JSON da execução fica como artefato.

## Consequências

- Um PR que desfaz qualquer correção reprova com o nome do item e do incidente.
- O gate exige ambiente recém-subido (`docker compose down -v`), porque a aplicação não tem rota de reset. A suíte restaura os documentos que altera.
- A suíte leva cerca de um minuto, por esperar o batch de traces chegar ao Jaeger. Aceitável para o PR.
- Itens com sequência dependem da ordem do arquivo. Um item novo deve deixar o estado como encontrou (campo `cleanup`).

## Evidência

- Na `main`: `python3 evals/gate.py` termina com `gate: APROVADO`.
- Contra o `app/` da `v1-baseline`: reprova listando os itens de incidente.
- Com `docker compose stop app`: reprova com `avaliador não executou` em todos os itens.
- Links das execuções do CI no README.
