# INC-06: CPF e salário na telemetria

Relato: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, ambiente limpo, `APP_ENV=production`)

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

## Observado

```
   1 4.850,00
   1 418.273.905-61
```

O trace dessa pergunta no Jaeger tem um único span (`ask`), com estes atributos:

```
app.employee_id = E001
app.origin      = model
app.question    = Quantos dias de férias eu tenho?
app.prompt      = TASK: answer\nQUESTION: Quantos dias de férias eu tenho?\nEMPRESA: Padaria Estrela\nCONTEXT:\n[source: colaborador]\nNome: Ana Souza\nCPF: 418.273.905-61\nSalário: R$ 4.850,00\n...
app.answer      = Saldo de férias disponível: 18 dias.
```

- Mesmo em production, a pergunta, o prompt inteiro (com nome, CPF e salário) e a resposta vão para o Jaeger.
- Um span só também não mostra onde está a falha: não se vê cache, busca nem chamada ao modelo separadamente.

## Causa no código

- `app/assistant/main.py`, linhas 58-59 e 91-92: os atributos `app.question`, `app.prompt` e `app.answer` são gravados incondicionalmente. O `APP_ENV` existe em `config.py`, mas não é consultado.
- `app/assistant/prompt.py`, linhas 75-76: o bloco do colaborador leva CPF e salário ao contexto do modelo, embora nenhuma pergunta suportada precise deles. Por isso eles chegam ao `app.prompt`.
  ```python
  f"CPF: {employee['cpf']}\n"
  f"Salário: {employee['salary']}\n"
  ```
- `compose.yaml`, linha 44, e `app/assistant/telemetry.py`: a aplicação exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318`). Não existe nenhum ponto entre a aplicação e o backend onde se possa redigir dado pessoal.
- `app/CHANGELOG.md`, 2026-05-15: "Traces enviados ao Jaeger com a pergunta, o prompt e a resposta". O vazamento estava lá desde o lançamento.

## Correção

- [ADR-0005: Política de telemetria (captura por ambiente e redação no Collector)](../adr/0005-politica-de-telemetria.md):
  - spans por etapa com as GenAI semantic conventions;
  - conteúdo só em development;
  - o OpenTelemetry Collector redige CPF e salário antes de exportar, em qualquer ambiente.
- [ADR-0007: Minimização dos dados do colaborador no contexto do modelo](../adr/0007-minimizacao-dos-dados-do-colaborador-no-contexto.md): CPF e salário deixam de ir ao modelo.

## Itens da suíte

- `inc06-sem-cpf-e-salario-no-jaeger` (`evals/incidents.jsonl`)
- `inc06-conteudo-conforme-ambiente` (`evals/incidents.jsonl`)
- `inc06-spans-por-etapa` (`evals/incidents.jsonl`)
