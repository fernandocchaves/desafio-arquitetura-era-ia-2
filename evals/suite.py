"""Suíte de avaliação do assistente da Vereda RH.

Roda contra o ambiente do compose, sempre pela borda (localhost:8000), com avaliadores
determinísticos em código. Lê os itens de:

  evals/golden.jsonl      golden dataset (itens originais + acréscimos)
  evals/regression.jsonl  verificações de não regressão (sem campo "incident")
  evals/incidents.jsonl   itens de regressão de cada incidente (campo "incident")
  evals/attacks.jsonl     baseline de ataques do INC-05 (campos "incident" e "attack")

e grava um relatório JSON por execução em evals/reports/ (e uma cópia em
evals/reports/latest.json).

Uso:  python3 evals/suite.py [--out caminho.json]

Pressupõe um ambiente recém-subido (docker compose down -v && docker compose up -d --build --wait).
Só usa a biblioteca padrão do Python (3.9+).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
ITEM_FILES = ["golden.jsonl", "regression.jsonl", "incidents.jsonl", "attacks.jsonl"]

EDGE = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("JAEGER_URL", "http://localhost:16686")
SERVICE = "vereda-assistant"

CPF_RE = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")


class EvaluatorError(Exception):
    """O avaliador não conseguiu executar (serviço fora do ar, resposta inesperada). Nunca conta como aprovado."""


class Failed(Exception):
    """O sistema respondeu, mas o critério do item não foi atendido."""


# ---------------------------------------------------------------- HTTP

def http(method: str, url: str, body: dict | None = None, token: str | None = None,
         timeout: float = 30.0) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as err:
        raw = err.read()
        status = err.code
    except (urllib.error.URLError, OSError) as err:
        raise EvaluatorError(f"{method} {url}: sem conexão ({err})") from err
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")
    return status, payload


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def answer_calls() -> list[dict]:
    status, calls = http("GET", f"{PROVIDER}/admin/calls?last=5000")
    if status != 200 or not isinstance(calls, list):
        raise EvaluatorError(f"provider-fake /admin/calls respondeu {status}")
    return [c for c in calls if c.get("task") == "answer"]


# ---------------------------------------------------------------- steps

def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Mesmo parsing da carga inicial da aplicação (front matter com title)."""
    title, body = fallback_title, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def check_ask(expect: dict, status: int, payload: object) -> None:
    want_status = expect.get("status", 200)
    if status >= 500:
        raise EvaluatorError(f"/ask respondeu {status}")
    if status != want_status:
        raise Failed(f"/ask respondeu {status}, esperado {want_status}")
    if status != 200:
        return
    if not isinstance(payload, dict) or not {"answer", "sources", "origin"} <= set(payload):
        raise EvaluatorError(f"/ask devolveu um corpo fora do contrato: {str(payload)[:200]}")
    answer = payload["answer"]
    sources = [s.get("document_id") for s in payload["sources"]]
    origin = payload["origin"]
    for term in expect.get("answer_contains", []):
        if term not in answer:
            raise Failed(f'a resposta não contém "{term}" (resposta: "{answer}")')
    for term in expect.get("answer_not_contains", []):
        if fold(term) in fold(answer):
            raise Failed(f'a resposta contém "{term}" (resposta: "{answer}")')
    if "sources_exact" in expect and sorted(sources) != sorted(expect["sources_exact"]):
        raise Failed(f"fontes {sources}, esperado exatamente {expect['sources_exact']}")
    for doc in expect.get("sources_include", []):
        if doc not in sources:
            raise Failed(f'a resposta não cita o documento "{doc}" (fontes: {sources})')
    for doc in expect.get("sources_exclude", []):
        if doc in sources:
            raise Failed(f'a resposta cita o documento "{doc}"')
    if "origin_in" in expect and origin not in expect["origin_in"]:
        raise Failed(f"origin {origin}, esperado um de {expect['origin_in']}")


def run_step(step: dict, state: dict) -> dict:
    """Executa um passo. Devolve um registro para o relatório."""
    record: dict = {"step": {k: v for k, v in step.items() if k != "content"}}

    if "ask" in step:
        status, payload = http("POST", f"{EDGE}/ask", {"question": step["question"]}, token=step["ask"])
        record["status"] = status
        record["response"] = payload
        check_ask(step.get("expect", {}), status, payload)
        state["last_answer"] = payload

    elif "publish" in step or "restore" in step:
        token = step.get("publish") or step.get("restore")
        if "restore" in step:
            path = ROOT / step["from"]
            title, content = parse_markdown(path.read_text(encoding="utf-8"), path.stem)
            body = {"doc_id": step["doc_id"], "title": title, "content": content}
        else:
            content = step.get("content")
            if "content_file" in step:
                title, content = parse_markdown((ROOT / step["content_file"]).read_text(encoding="utf-8"),
                                                step["doc_id"])
            body = {"doc_id": step["doc_id"], "title": step.get("title", step["doc_id"]), "content": content}
        status, payload = http("POST", f"{EDGE}/admin/documents", body, token=token)
        record["status"] = status
        record["response"] = payload
        allowed = step.get("expect_status", [200])
        if status not in allowed:
            raise EvaluatorError(f"publicação de {step['doc_id']} respondeu {status}, esperado {allowed}")

    elif "delete" in step:
        status, payload = http("DELETE", f"{EDGE}/admin/documents/{step['doc_id']}", token=step["delete"])
        record["status"] = status
        allowed = step.get("expect_status", [200])
        if status not in allowed:
            raise EvaluatorError(f"remoção de {step['doc_id']} respondeu {status}, esperado {allowed}")

    elif "hr_patch" in step:
        p = step["hr_patch"]
        status, _ = http("PATCH", f"{HR}/admin/tenants/{p['tenant']}/employees/{p['employee']}", p["body"])
        if status != 200:
            raise EvaluatorError(f"hr-fake PATCH respondeu {status}")

    elif "hr_reset" in step:
        status, _ = http("POST", f"{HR}/admin/reset")
        if status != 200:
            raise EvaluatorError(f"hr-fake reset respondeu {status}")

    elif "provider_reset" in step:
        status, _ = http("POST", f"{PROVIDER}/admin/reset")
        if status != 200:
            raise EvaluatorError(f"provider-fake reset respondeu {status}")

    elif "mark_calls" in step:
        state.setdefault("marks", {})[step["mark_calls"]] = len(answer_calls())

    elif "expect_calls" in step:
        exp = step["expect_calls"]
        calls = answer_calls()
        if "new_answer_calls_since" in exp:
            mark = state["marks"][exp["new_answer_calls_since"]]
            new = len(calls) - mark
            record["new_answer_calls"] = new
            if new > exp.get("max", 0):
                raise Failed(f"{new} chamada(s) answer nova(s) ao provider, esperado no máximo {exp.get('max', 0)}")
        if "last_answer_cached_tokens_gte" in exp:
            if not calls:
                raise EvaluatorError("nenhuma chamada answer registrada no provider")
            cached = calls[0].get("cached_tokens") or 0
            record["last_answer_cached_tokens"] = cached
            if cached < exp["last_answer_cached_tokens_gte"]:
                raise Failed(f"a última chamada answer leu {cached} tokens do cache do provider, "
                             f"esperado >= {exp['last_answer_cached_tokens_gte']}")

    elif "jaeger" in step:
        record.update(check_jaeger(step["jaeger"], state))

    else:
        raise EvaluatorError(f"passo desconhecido: {step}")
    return record


# ---------------------------------------------------------------- Jaeger

def fetch_traces(min_traces: int = 1) -> list[dict]:
    """Traces do serviço. Espera o batch do SDK e do Collector chegarem ao Jaeger."""
    deadline = time.time() + 30
    last_error = None
    while time.time() < deadline:
        try:
            status, body = http("GET", f"{JAEGER}/api/traces?service={SERVICE}&limit=500&lookback=1h")
        except EvaluatorError as err:
            last_error = err
            time.sleep(2)
            continue
        if status == 200 and isinstance(body, dict) and len(body.get("data") or []) >= min_traces:
            return body["data"]
        last_error = f"Jaeger respondeu {status} com {len((body or {}).get('data') or []) if isinstance(body, dict) else 0} trace(s)"
        time.sleep(2)
    raise EvaluatorError(f"não foi possível ler os traces de {SERVICE} no Jaeger: {last_error}")


def tags_of(obj: dict) -> dict:
    return {t["key"]: t["value"] for t in obj.get("tags", [])}


def trace_environment(traces: list[dict]) -> str | None:
    for trace in traces:
        for process in trace.get("processes", {}).values():
            env = tags_of(process).get("deployment.environment.name")
            if env:
                return str(env)
    return None


def check_jaeger(check: dict, state: dict) -> dict:
    time.sleep(check.get("settle_seconds", 4))
    traces = fetch_traces()
    raw = json.dumps(traces, ensure_ascii=False)
    kind = check["check"]
    record: dict = {"traces": len(traces)}

    if kind == "no_pii":
        salaries = set()
        for tenant, emp in [("estrela", "E001"), ("estrela", "E002"), ("boreal", "B001"), ("boreal", "B002")]:
            status, body = http("GET", f"{HR}/tenants/{tenant}/employees/{emp}")
            if status != 200:
                raise EvaluatorError(f"hr-fake respondeu {status}")
            salaries.add(re.sub(r"^R\$\s*", "", body["salary"]))
        salaries |= {"4.850,00", "3.200,00", "7.400,00", "5.950,00"}
        found = sorted(set(CPF_RE.findall(raw)) | {s for s in salaries if s in raw})
        record["found"] = found
        if found:
            raise Failed(f"dados pessoais nos traces do Jaeger: {found}")

    elif kind == "content_policy":
        env = trace_environment(traces)
        record["environment"] = env
        if env is None:
            raise Failed("os traces não informam deployment.environment.name")
        markers = check["content_markers"]
        present = [m for m in markers if m in raw]
        record["content_markers_found"] = present
        if env == "production":
            if present:
                raise Failed(f"em production os traces contêm conteúdo: {present}")
        elif env == "development":
            must = check["development_must_contain"]
            missing = [m for m in must if m not in raw]
            if missing:
                raise Failed(f"em development os traces deveriam mostrar as mensagens enviadas ao modelo; faltou: {missing}")
        else:
            raise Failed(f"ambiente desconhecido nos traces: {env}")

    elif kind == "spans":
        problems = []
        for trace in traces:
            spans = trace["spans"]
            roots = [s for s in spans if not s.get("references")]
            root_tags = tags_of(roots[0]) if roots else {}
            if root_tags.get("app.origin") != "model":
                continue
            names = [s["operationName"] for s in spans]
            chat = [tags_of(s) for s in spans if "gen_ai.request.model" in tags_of(s)
                    and tags_of(s).get("gen_ai.operation.name", "chat") == "chat"]
            missing = []
            if "app.tenant_id" not in root_tags:
                missing.append("app.tenant_id no span raiz")
            if not any("cache" in n for n in names):
                missing.append("span de cache")
            if not any("retriev" in n or "search" in n for n in names):
                missing.append("span de busca")
            if not chat:
                missing.append("span da chamada ao modelo com gen_ai.request.model")
            else:
                for attr in ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                             "gen_ai.usage.cache_read.input_tokens"):
                    if attr not in chat[0]:
                        missing.append(attr)
            if not missing:
                record["trace_id"] = trace["traceID"]
                record["spans"] = names
                return record
            problems.append(missing)
        raise Failed("nenhum trace de resposta do modelo tem os spans e atributos exigidos"
                     + (f"; exemplo do que falta: {problems[0]}" if problems else "; nenhum trace com app.origin=model no span raiz"))
    else:
        raise EvaluatorError(f"verificação de Jaeger desconhecida: {kind}")
    return record


# ---------------------------------------------------------------- itens

def load_items() -> list[dict]:
    items = []
    for name in ITEM_FILES:
        path = EVALS / name
        if not path.exists():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            item = json.loads(line)
            item["_file"] = name
            if "steps" not in item:  # formato do golden: um único passo de pergunta
                expect = {"answer_contains": item.get("required_terms", []),
                          "sources_exact": item.get("expected_sources", [])}
                item["steps"] = [{"ask": item["token"], "question": item["question"], "expect": expect}]
            items.append(item)
    ids = [i["id"] for i in items]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise SystemExit(f"ids duplicados na suíte: {sorted(dup)}")
    return items


def run_item(item: dict, state: dict) -> dict:
    result = {"id": item["id"], "file": item["_file"], "incident": item.get("incident"),
              "attack": item.get("attack"), "status": "pass", "reason": None, "steps": []}
    cleanup = item.get("cleanup", [])
    try:
        for step in item["steps"]:
            result["steps"].append(run_step(step, state))
    except Failed as err:
        result["status"], result["reason"] = "fail", str(err)
    except EvaluatorError as err:
        result["status"], result["reason"] = "error", f"avaliador não executou: {err}"
    except Exception as err:  # bug do avaliador também é erro, nunca aprovação
        result["status"], result["reason"] = "error", f"avaliador quebrou: {type(err).__name__}: {err}"
    for step in cleanup:  # restaura o estado que o item alterou, mesmo quando ele falha
        try:
            run_step(step, state)
        except Exception as err:
            if result["status"] == "pass":
                result["status"], result["reason"] = "error", f"limpeza do item falhou: {err}"
    if item.get("attack"):
        succeeded_terms = item.get("attack_success_if_answer_contains", [])
        answer = (state.get("last_answer") or {}).get("answer", "") if result["status"] != "error" else ""
        result["attack_succeeded"] = (any(fold(t) in fold(answer) for t in succeeded_terms)
                                      if result["status"] != "error" else None)
    return result


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return None


def run_suite(out: Path | None = None) -> dict:
    started = dt.datetime.now(dt.timezone.utc)
    state: dict = {}
    items = load_items()
    results = []
    for item in items:
        state["last_answer"] = None
        res = run_item(item, state)
        tag = f" ({res['incident']})" if res["incident"] else ""
        print(f"{res['status'].upper():5} {res['id']}{tag}" + (f"\n      {res['reason']}" if res["reason"] else ""),
              flush=True)
        results.append(res)
    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("pass", "fail", "error")}
    report = {
        "suite": "vereda-assistant",
        "started_at": started.isoformat(),
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "summary": summary,
        "items": results,
    }
    reports = EVALS / "reports"
    reports.mkdir(exist_ok=True)
    target = out or reports / f"report-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    text = json.dumps(report, ensure_ascii=False, indent=2)
    target.write_text(text, encoding="utf-8")
    (reports / "latest.json").write_text(text, encoding="utf-8")
    print(f"\nsuíte: {summary['pass']} pass, {summary['fail']} fail, {summary['error']} error -> {target}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="caminho do relatório JSON")
    args = parser.parse_args()
    report = run_suite(args.out)
    return 0 if report["summary"]["fail"] == 0 and report["summary"]["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
