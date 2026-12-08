# 0001. Escopar os caches de resposta pela empresa e não cachear respostas pessoais

- Status: aceita
- Data: 2026-12-08
- Nível: solução

## Contexto

Incidentes [INC-01](../incidents/INC-01.md) e [INC-02](../incidents/INC-02.md). Os dois caches de resposta (exato e semântico) eram globais:

- a chave do exato era só a pergunta normalizada;
- o semântico buscava o vizinho mais próximo na tabela inteira.

A resposta, porém, depende de mais coisas além do texto da pergunta:

- da empresa, cujos documentos formam o contexto;
- nas perguntas pessoais, do colaborador e do momento, já que o saldo de férias vem do `hr-fake` e muda.

Resultado:

- o Bruno (Boreal) recebeu o vale-refeição da Estrela, com `origin: semantic_cache`;
- o Carlos recebeu o saldo da Ana, com `origin: exact_cache`;
- o saldo não mudava depois de um PATCH no `hr-fake`.

Restrições:

- os dois caches continuam existindo e servindo o que pode ser reaproveitado. Desligar o cache resolve os incidentes, mas devolve o custo do INC-04;
- a mesma pergunta sobre política, feita por outro colaborador da mesma empresa, precisa vir do cache sem chamar o modelo.

## Opções consideradas

1. Desligar os caches. Resolve os dois incidentes, mas viola a restrição e multiplica as chamadas `answer`.
2. Pôr empresa e colaborador na chave de todas as respostas. Isola, mas o cache de política deixa de ser compartilhado entre colegas da mesma empresa, que é o caso de maior aproveitamento. O saldo continuaria desatualizado depois de uma mudança no `hr-fake`.
3. Pôr a empresa na chave de todas as respostas, e tirar dos caches as respostas montadas com dados do colaborador. Elas não são lidas nem gravadas em cache.
4. Opção 3 com TTL curto para as respostas pessoais. Ainda serviria dado velho dentro do TTL, e o ganho é pequeno: cada pergunta pessoal já faz uma chamada ao `hr-fake`.

## Decisão

Opção 3.

- **Empresa no cache.** O `tenant_id` entra na chave do cache exato (`sha256(tenant_id \0 pergunta_normalizada)`) e numa coluna própria nas duas tabelas. A busca semântica filtra `WHERE tenant_id = %s` antes de ordenar por distância. A empresa vem da borda (`X-Tenant-Id`), nunca do corpo da requisição.
- **Pergunta pessoal fora do cache.** Uma pergunta classificada como pessoal (`hr.is_personal`, a mesma regra que decide buscar dados no `hr-fake`) não consulta nenhum dos caches e não grava neles. A resposta é sempre gerada com o dado atual do `hr-fake`.

Regra geral, para qualquer cache derivado de IA neste sistema: a chave contém tudo de que a resposta depende. O que depende de uma pessoa ou do momento não é reaproveitado.

## Consequências

- Uma empresa nunca recebe resposta gerada para outra, por nenhum dos dois caches.
- O cache continua valendo dentro da empresa: a mesma pergunta de política feita por um colega volta do cache, sem chamada `answer`.
- Toda pergunta pessoal chama o modelo, o que custa mais por pergunta pessoal. O efeito é amortecido pelo cache de prompt do provider (ADR-0003).
- A segurança do INC-02 depende da classificação de pergunta pessoal, que é por palavras-chave (fora do escopo do desafio). Uma pergunta pessoal sem "eu/meu/minha" não busca dados do colaborador, então não monta resposta com dado pessoal, e por isso pode ser cacheada sem vazar nada.
- O schema mudou (coluna `tenant_id` nas duas tabelas). O ambiente sobe com `docker compose down -v`, sem migração.

## Evidência

- Itens da suíte:
  - `inc01-vr-boreal-depois-da-estrela` e `inc01-va-estrela-depois-da-boreal` (INC-01);
  - `inc02-saldo-de-cada-um` e `inc02-saldo-atualizado-no-hr` (INC-02);
  - não regressão: `cache-mesma-empresa-reaproveita` e `cache-semantico-mesma-empresa`.
- Pela borda:
  ```bash
  ask tok-ana "Qual o valor do vale-refeição?"      # origin model, R$ 35,00
  ask tok-bruno "qual é o valor do vale-refeição?"  # sem R$ 35,00 e sem vale-refeicao
  ask tok-carlos "Qual o valor do vale-refeição?"   # origin exact_cache; nenhuma chamada answer nova em /admin/calls
  ```
- No Jaeger, uma pergunta pessoal tem `app.personal = true` no span raiz e nenhum span `cache.*`.
- Código: `app/assistant/cache.py` (funções `exact_key` e `get_semantic`) e `app/assistant/main.py` (variável `personal`).
