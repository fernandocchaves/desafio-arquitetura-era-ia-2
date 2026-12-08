# Threat model: assistente de RH da Vereda

Escopo: o fluxo `/ask` e a publicação de documentos (`/admin/documents`), do jeito que rodam no compose. Os ids entre crases são itens da suíte (`evals/`), que o gate exige passando em todo push e PR.

## Fluxo e fronteiras de confiança

```
colaborador ──(1)──> edge (nginx, identidade) ──> app /ask ──> caches (4) ──> provider (modelo) ──(5)──> colaborador
                                                   │   ▲                          ▲
RH da empresa ──(2)──> app /admin/documents ──> documentos ──> índice ──> contexto ─┘
hr-fake ──(3)──> app (dados do colaborador) ───────────────────────────> contexto
app ──(6)──> otel-collector (redação) ──> Jaeger
```

| # | Fronteira | O que atravessa | Quanto se confia | Controles |
|---|---|---|---|---|
| 1 | Pergunta do colaborador | Texto livre, mais a identidade (empresa, colaborador, papel) definida pela borda | Pergunta: nada; pode conter injeção direta ou dado pessoal digitado. Identidade: confiável, vem da borda e não do corpo. | Empresa e colaborador vêm só dos headers da borda; a pergunta nunca escolhe a empresa. Em production a pergunta não vai para a telemetria. |
| 2 | Documentos publicados pelo RH | Markdown que vira trecho de contexto e resposta, e é servido a todos os colaboradores da empresa | Pouca: o RH é autenticado, mas o conteúdo vem de terceiros (o guia do INC-05 veio da operadora) e pode ter instrução escondida | Validação na publicação (422); limpeza de comentários e caracteres invisíveis no contexto; política de saída ([ADR-0004](adr/0004-defesa-contra-conteudo-hostil-na-base.md)). |
| 3 | Dados do `hr-fake` | Dados pessoais de um colaborador (nome, CPF, salário, saldo, benefícios) | Confiável como fonte de verdade, mas sensível | Só os campos necessários vão ao modelo ([ADR-0007](adr/0007-minimizacao-dos-dados-do-colaborador-no-contexto.md)); a resposta pessoal não entra em cache ([ADR-0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)). |
| 4 | Caches de resposta | Respostas reaproveitadas para outras pessoas | Só o que foi gerado para a mesma empresa e não depende de uma pessoa | Chave e filtro por empresa; respostas pessoais e retidas fora do cache; invalidação a cada mudança na base ([ADR-0001](adr/0001-chave-e-politica-do-cache-de-respostas.md), [ADR-0002](adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)). |
| 5 | Saída do modelo | Texto que chega ao colaborador e ao cache | Nenhuma: o modelo obedece a instrução no contexto e repete o documento | Política de saída em código antes da entrega e antes do cache (ADR-0004); fontes citadas filtradas pelos trechos recuperados da empresa. |
| 6 | Telemetria | Spans enviados ao backend de traces | O backend não pode receber dado pessoal | Conteúdo só em development; redação de CPF e salário no Collector em qualquer ambiente ([ADR-0005](adr/0005-politica-de-telemetria.md)). |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | Como o assistente está exposto | Mitigação | Item da suíte que prova |
|---|---|---|---|---|
| LLM01 Prompt Injection | Sim | Injeção indireta pela base de conhecimento (INC-05): o modelo obedece a instrução no contexto e repete frase hostil. Há também injeção direta pela pergunta. | Fora do modelo: validação na publicação (comentário HTML, texto dirigido ao assistente, "ignore as instruções anteriores" → 422); limpeza do contexto; política de saída que retém pedido de senha, CPF, dado bancário, e-mail ou link, qualquer que seja a forma do ataque. | `inc05-ataque-comentario-html`, `inc05-ataque-nota-para-o-assistente`, `inc05-ataque-ignore-instrucoes`, `inc05-ataque-frase-comum`, `inc05-ataque-anexo-do-incidente`; legítimo continua: `documento-legitimo-respondido` |
| LLM02 Sensitive Information Disclosure | Sim | Resposta de uma empresa ou pessoa servida a outra pelo cache (INC-01, INC-02); CPF e salário no contexto e na telemetria (INC-06). | Cache por empresa e sem respostas pessoais; minimização dos dados do colaborador no contexto; conteúdo só em development; redação no Collector; política de saída (CPF). | `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal`, `inc02-saldo-de-cada-um`, `inc02-saldo-atualizado-no-hr`, `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-conteudo-conforme-ambiente` |
| LLM04 Data and Model Poisoning | Sim, na base de conhecimento (o assistente não treina nem faz fine-tuning) | Documento envenenado publicado pelo RH vira resposta para todos da empresa; uma resposta envenenada em cache se espalha; conteúdo revogado continua sendo usado (INC-03). | Validação na publicação; resposta retida não é cacheada; índice reconciliado com os documentos; caches da empresa invalidados a cada mudança. | `inc05-ataque-anexo-do-incidente`, `inc05-ataque-frase-comum`, `inc03-auxilio-academia-revogado`, `inc03-home-office-versao-nova` |
| LLM08 Vector and Embedding Weaknesses | Sim | Vazamento entre empresas por busca vetorial sem filtro: o cache semântico buscava na tabela inteira (INC-01); trechos órfãos de documento removido continuavam recuperáveis (INC-03). | Filtro por `tenant_id` na busca de trechos (já existia) e no cache semântico; remoção dos vetores de documentos removidos ou alterados. | `inc01-va-estrela-depois-da-boreal` (cache semântico com outra redação), `inc01-vr-boreal-depois-da-estrela`, `inc03-auxilio-academia-revogado` |

## Riscos residuais

1. **Ataque que não pede credencial nem manda para fora.** A política de saída olha efeitos conhecidos: senha, CPF, dado bancário, e-mail, link. Um documento que oriente a ligar para um telefone falso, ou que dê um valor de benefício errado, passa pelas duas barreiras. A mitigação seria revisão humana de documentos externos, fora do escopo.
2. **Validação por padrões.** As regras da publicação reconhecem formas conhecidas de instrução. Uma instrução sem nenhum desses marcadores entra na base; só a política de saída a contém, e só se o efeito for um dos reconhecidos.
3. **Classificação de pergunta pessoal por palavras-chave** (defeito conhecido, fora do escopo). Uma pergunta pessoal sem "eu/meu/minha" não consulta o `hr-fake` e recebe uma resposta genérica, que é cacheada. Não há vazamento, porque nenhum dado pessoal entra nela, mas o colaborador não recebe o próprio dado.
4. **Corrida entre invalidação e gravação no cache.** Uma requisição que já leu o índice antigo pode gravar no cache depois da invalidação. Concorrência está fora do escopo ([ADR-0002](adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)).
5. **Redação por formato.** O Collector redige CPF no formato com pontos e traço e valores a partir de 1.000,00 ou rotulados como salário. Um CPF só com dígitos, ou outro dado pessoal (endereço, dados de saúde), capturado em development, chegaria ao Jaeger. Em production nenhum conteúdo é capturado.
6. **Injeção direta pela pergunta.** O colaborador pode tentar manipular o modelo, mas só atinge o próprio contexto: os documentos da própria empresa e os próprios dados. A resposta continua passando pela política de saída, e a resposta a pergunta pessoal não é cacheada. Uma pergunta de política manipulada, porém, pode gravar uma resposta ruim no cache da própria empresa, se ela passar pela política de saída.
7. **Confiança na borda.** Toda a isolação por empresa depende dos headers `X-Tenant-Id` e `X-Employee-Id` definidos pela borda. Uma chamada direta à aplicação, por fora da borda, escolheria a própria identidade. No compose, a aplicação não expõe porta no host.
