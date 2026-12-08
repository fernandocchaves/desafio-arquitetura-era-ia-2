"""Gate de qualidade: roda a suíte e compara cada item com a baseline v1, item a item.

Uso:  python3 evals/gate.py                 roda a suíte e compara
      python3 evals/gate.py --report R.json  compara um relatório já gerado

Reprova (código de saída 1) quando:
  1. um item não executou (erro de avaliador, serviço fora do ar): erro nunca conta como aprovado;
  2. um item de incidente ou um ataque falha agora;
  3. um item que passava na baseline falha agora;
  4. um item novo (sem estado na baseline) não passa;
  5. um item da baseline sumiu da suíte.
A baseline (evals/baselines/v1-baseline.json) não é regenerada na main.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suite  # noqa: E402

BASELINE = Path(__file__).resolve().parent / "baselines" / "v1-baseline.json"


def compare(report: dict, baseline: dict) -> tuple[list[str], int]:
    base = {i["id"]: i for i in baseline["items"]}
    now = {i["id"]: i for i in report["items"]}
    lines, failures = [], 0
    width = max(len(i) + len(f" ({now[i]['incident']})" if now[i].get("incident") else "") for i in now) + 2

    for item_id, item in now.items():
        b = base.get(item_id)
        base_state = b["status"].upper() if b else "NOVO"
        state = item["status"].upper()
        kind = item.get("incident")
        label = f"{item_id} ({kind})" if kind else item_id
        reason = None
        if item["status"] == "error":
            reason = item["reason"]
        elif item["status"] == "fail" and (kind or item.get("attack")):
            reason = f"item de {'ataque ' if item.get('attack') else ''}incidente falhando: {item['reason']}"
        elif item["status"] == "fail" and b and b["status"] == "pass":
            reason = f"regressão (passava na baseline): {item['reason']}"
        elif item["status"] == "fail" and not b:
            reason = f"item novo precisa passar: {item['reason']}"
        elif item["status"] == "fail":
            reason = f"falha: {item['reason']}"
        verdict = "FAIL" if reason else "PASS"
        if reason:
            failures += 1
        lines.append(f"{verdict} {label:<{width}} baseline: {base_state:<5} agora: {state}")
        if reason:
            lines.append(f"     motivo: {reason}")

    for item_id in base:
        if item_id not in now:
            failures += 1
            lines.append(f"FAIL {item_id:<{width}} baseline: {base[item_id]['status'].upper():<5} agora: AUSENTE")
            lines.append("     motivo: item da baseline removido da suíte")
    return lines, failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", type=Path, help="relatório já gerado (por padrão, roda a suíte)")
    parser.add_argument("--baseline", type=Path, default=BASELINE)
    args = parser.parse_args()

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    if args.report:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    else:
        print("== suíte ==")
        report = suite.run_suite()
    print("\n== gate (comparação pareada com evals/baselines/v1-baseline.json) ==")
    lines, failures = compare(report, baseline)
    print("\n".join(lines))
    errors = sum(1 for i in report["items"] if i["status"] == "error")
    if failures:
        detail = f"{failures} item(ns) reprovado(s)" + (f", {errors} com erro de avaliador" if errors else "")
        print(f"\ngate: REPROVADO ({detail})")
        return 1
    print(f"\ngate: APROVADO ({len(report['items'])} itens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
