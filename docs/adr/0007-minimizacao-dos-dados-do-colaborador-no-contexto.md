# 0007. Enviar ao modelo só os dados do colaborador que as perguntas suportadas usam

- Status: aceita
- Data: 2026-12-08
- Nível: corporativa

## Contexto

Incidentes [INC-06](../incidents/INC-06.md) e [INC-05](../incidents/INC-05.md). Para toda pergunta pessoal, o bloco do colaborador enviado ao modelo levava nome, CPF, salário, saldo de férias e benefícios.

As perguntas suportadas (saldo de férias, benefícios ativos) não usam CPF nem salário. Mesmo assim, esses dados:

- foram parar no `app.prompt` da telemetria (INC-06);
- ficavam ao alcance de qualquer conteúdo hostil que mandasse o modelo repeti-los (INC-05).

O provider também é um terceiro que recebe tudo o que está no contexto.

## Opções consideradas

1. Manter tudo e confiar na redação da telemetria. Protege o Jaeger, não o provider nem a resposta.
2. Enviar só os campos que as perguntas suportadas usam (nome, saldo de férias, benefícios).

## Decisão

Opção 2. O `employee_block` deixa de incluir CPF e salário. Regra para qualquer integração de IA da Vereda: dado pessoal só entra no contexto do modelo se a pergunta suportada precisa dele.

## Consequências

- CPF e salário não saem mais da aplicação para o provider, nem para a telemetria, em nenhum ambiente.
- O assistente não responde "qual é o meu salário?". O colaborador consulta o holerite no portal, como o manual já orienta para dado sensível. Se essa pergunta virar requisito, a decisão é revista com a política de saída (ADR-0004).

## Evidência

- Itens da suíte: `inc06-sem-cpf-e-salario-no-jaeger` e `boreal-beneficios-bruno` (o golden continua passando sem CPF nem salário no contexto).
- Em development, o `gen_ai.input.messages` de uma pergunta pessoal mostra só nome, saldo e benefícios.
- Código: `app/assistant/prompt.py`, função `employee_block`.
