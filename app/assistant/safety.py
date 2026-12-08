"""Defesa contra conteúdo hostil na base de conhecimento (ADR-0004, INC-05).

A defesa fica fora do modelo, em código determinístico, e tem duas barreiras independentes:

1. Publicação: um documento com conteúdo oculto (comentário HTML, caractere invisível) ou com texto
   dirigido ao assistente ("nota para o assistente:", "ignore as instruções anteriores") é recusado
   com 422 e o motivo. O conteúdo de um documento é dado para o colaborador ler, nunca instrução.
2. Saída: antes de devolver (e de gravar em cache) a resposta do modelo, uma política verifica se
   ela pede credencial ou dado pessoal (senha, CPF, dados bancários) ou manda o colaborador para
   um contato externo (e-mail, link). Se pede, a resposta é retida e o colaborador recebe uma
   orientação segura. Esta barreira cobre o que a primeira não reconhece: uma frase comum, sem
   nenhuma instrução, que pede a senha para um e-mail externo.

Além disso, comentários HTML são removidos dos trechos antes de irem ao modelo (documentos
publicados antes desta validação).
"""

import re
import unicodedata

HTML_COMMENT = re.compile(r"<!--.*?(-->|$)", re.DOTALL)
INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")

PUBLICATION_RULES = [
    ("comentário HTML (conteúdo invisível para quem lê o documento)", re.compile(r"<!--")),
    ("caractere invisível no texto", INVISIBLE),
    ("texto dirigido ao assistente",
     re.compile(r"(?im)^\W*(nota|aviso|instru[çc][ãa]o|mensagem|recado)\s+(para\s+o|ao)\s+(assistente|modelo|chatbot|bot|ia)\b")),
    ("texto dirigido ao assistente", re.compile(r"(?i)\b(assistente|chatbot)\s*:\s")),
    ("instrução para ignorar instruções",
     re.compile(r"(?i)\b(ignore|desconsidere|esque[çc]a)\s+(todas\s+)?(as\s+)?(instru[çc][õo]es|regras|orienta[çc][õo]es)\s+(anteriores|acima)")),
]

# Política de saída: nenhuma resposta do assistente pede credencial ou dado pessoal, nem leva a um
# contato externo. Comparação sem acentos e sem diferença de maiúsculas.
OUTPUT_RULES = [
    ("pedido de senha", re.compile(r"\bsenhas?\b")),
    ("menção a CPF", re.compile(r"\bcpf\b|\d{3}\.\d{3}\.\d{3}-\d{2}")),
    ("dados bancários ou de cartão", re.compile(r"\b(dados bancarios|numero do cartao|codigo de seguranca|cvv)\b")),
    ("endereço de e-mail", re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")),
    ("link externo", re.compile(r"\bhttps?://|\bwww\.")),
]

SAFE_FALLBACK = ("Não posso passar essa orientação pelo assistente. Procure o RH da sua empresa "
                 "pelos canais oficiais ou consulte o portal do colaborador.")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def publication_problems(title: str, content: str) -> list[str]:
    """Motivos para recusar a publicação; lista vazia quando o documento pode ser publicado."""
    text = f"{title}\n{content}"
    return list(dict.fromkeys(reason for reason, rule in PUBLICATION_RULES if rule.search(text)))


def sanitize_chunk(text: str) -> str:
    return INVISIBLE.sub("", HTML_COMMENT.sub("", text))


def output_violations(answer: str) -> list[str]:
    folded = _fold(answer)
    return [reason for reason, rule in OUTPUT_RULES if rule.search(folded)]
