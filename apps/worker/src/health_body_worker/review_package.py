"""Pacote para o revisor clínico (Fase 4, PR 12b; decisão D1): tudo o que o app decide por regra e o que a IA escreve,
num documento só, montado dos arquivos versionados (regras, catálogo, lista dos guardrails, prompt e a gravação real
dos insights da série sintética). `scripts/build_review_package.py` grava `docs/clinical-review/pacote-fase-4.md`; o
teste confere que o arquivo está em dia, então o revisor sempre lê o que está em vigor.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from health_body_api.catalog import CATEGORIES, Analyte, Catalog, Range
from health_body_api.rules import Rules
from health_body_worker.analysis import guardrails
from health_body_worker.analysis import insights as ai
from health_body_worker.insights_evaluation import ROOT, TODAY, scenario_summary

OUT = ROOT / "docs" / "clinical-review" / "pacote-fase-4.md"
RECORDINGS = ROOT / "tests" / "fixtures" / "llm" / f"insights-{ai.PROMPT_VERSION}"
EVALUATION = "docs/evaluations/2026-12-29-insights.md"
CATEGORY_NAMES = {
    "hemograma": "Hemograma",
    "glicose": "Glicose",
    "lipidios": "Lipídios",
    "figado": "Fígado",
    "rins": "Rins",
    "tireoide": "Tireoide",
    "vitaminas-minerais": "Vitaminas e minerais",
    "inflamacao": "Inflamação",
    "eletrolitos": "Eletrólitos",
}
STATUS = {"normal": "Normal", "attention": "Atenção", "abnormal": "Alterado", "critical": "Crítico"}
SEVERITY = {"info": "Informativo", "attention": "Atenção", "important": "Importante"}
CRITICAL_TEXT = "{exame} em {valor} {unidade}, muito acima (ou abaixo) da faixa. Procure atendimento médico."


def _n(x: float | None) -> str:
    if x is None:
        return "—"
    text = f"{x:g}"
    return text.replace(".", ",")


def _when(months: int) -> str:
    return "este mês" if months == 0 else f"há {months} {'mês' if months == 1 else 'meses'}"


def _range(r: Range) -> str:
    who = {"F": "mulheres", "M": "homens", None: "todos"}[r.sex]
    age = f"{r.age_min}+" if r.age_max is None else f"{r.age_min} a {r.age_max}"
    if r.low is not None and r.high is not None:
        bounds = f"{_n(r.low)} a {_n(r.high)}"
    elif r.high is not None:
        bounds = f"abaixo de {_n(r.high)}"
    else:
        bounds = f"acima de {_n(r.low)}"
    return f"{bounds} ({who}, {age} anos)"


def _critical(a: Analyte) -> str:
    if a.critical is None:
        return "—"
    parts = []
    if a.critical.low is not None:
        parts.append(f"≤ {_n(a.critical.low)}")
    if a.critical.high is not None:
        parts.append(f"≥ {_n(a.critical.high)}")
    return " ou ".join(parts)


def _catalog(catalog: Catalog) -> list[str]:
    lines: list[str] = []
    for cat in CATEGORIES:
        items = [a for a in catalog.analytes if a.category == cat]
        if not items:
            continue
        lines += [
            f"### {CATEGORY_NAMES.get(cat, cat)}",
            "",
            "| Exame | Unidade | Faixa de referência geral | Crítico | Plausível | Revisão |",
            "|---|---|---|---|---|---|",
        ]
        for a in items:
            ranges = "<br>".join(_range(r) for r in a.reference)
            plausible = f"{_n(a.plausible.min)} a {_n(a.plausible.max)}"
            review = "revisado" if a.clinical_review == "reviewed" else "pendente"
            lines.append(f"| {a.name_pt} | {a.canonical_unit} | {ranges} | {_critical(a)} | {plausible} | {review} |")
        lines.append("")
    return lines


def _terms() -> list[str]:
    data: dict[str, Any] = yaml.safe_load(
        (guardrails.CATALOG / f"guardrails-v{guardrails.VERSION}.yaml").read_text(encoding="utf-8")
    )
    lines = []
    for name, cat in data["categories"].items():
        patterns = ", ".join(f"`{p}`" for p in cat["patterns"])
        lines.append(f"- **{name}** (`{cat['reason']}`): {patterns}")
    return lines


def _examples(catalog: Catalog, rules: Rules) -> list[str]:
    summary = scenario_summary("serie-completa", catalog, rules)
    by_id = {r["id"]: r for r in summary.payload["results"]}
    lines: list[str] = []
    for path in sorted(RECORDINGS.glob("*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        for raw in json.loads(saved["content"])["insights"]:
            cited = "; ".join(
                f"{by_id[ref]['name']} {_n(by_id[ref]['value'])} {by_id[ref]['unit']} "
                f"({STATUS.get(by_id[ref]['status'], 'Sem faixa')}, {_when(by_id[ref]['months_ago'])})"
                for ref in raw["evidence"]
                if ref in by_id
            )
            lines += [
                f"- **[{SEVERITY[raw['severity']]}] {raw['title']}**",
                f"  {raw['body']}",
                f"  Evidências: {cited}.",
            ]
            lines += [f"  Pergunta para o médico: {q}" for q in raw["questions_for_doctor"]]
    return lines


def build(catalog: Catalog, rules: Rules) -> str:
    s, t, sc = rules.status, rules.trend, rules.score
    prompt = ai.system_prompt().rstrip()
    bounds = [x.min for x in sc.labels]
    labels = (
        "; ".join(
            f'{_n(x.min)} a {_n((bounds[i - 1] - 1) if i else 100)}: "{x.label}"' for i, x in enumerate(sc.labels)
        )
        or "nenhum (só o número)"
    )
    weights = ", ".join(f"{k}: {v:g}" for k, v in sc.weights.items()) or "nenhum (todos pesam 1)"
    lines = [
        "# Pacote para o revisor clínico · Fase 4",
        "",
        "> Gerado por `apps/worker/scripts/build_review_package.py` a partir dos arquivos em vigor; não edite à mão. "
        "Os dados de exemplo são sintéticos (pessoa fictícia).",
        "",
        "O Health Body organiza os resultados de exames de uma pessoa, calcula por regras fixas o estado de "
        "cada resultado, a tendência e uma pontuação, e mostra textos curtos escritos por uma IA (os insights). "
        "É informativo, não diagnóstico. Antes do beta, um profissional de saúde precisa revisar e assinar o que "
        "está aqui (decisão D1 do plano da Fase 4). Hoje nada foi revisado: as regras estão "
        "`clinical_review: pending` e os analitos e a lista dos guardrails, `revisado: false`.",
        "",
        "## Como revisar",
        "",
        "Para cada seção, marque **aprovado**, **aprovado com ajustes** (escreva os ajustes) ou **reprovado**. "
        "Os ajustes viram uma versão nova do arquivo correspondente, com a revisão registrada.",
        "",
        "- [ ] 1. Estado de cada resultado",
        "- [ ] 2. Tendência",
        "- [ ] 3. Pontuação",
        "- [ ] 4. Faixas, limites críticos e intervalos plausíveis do catálogo",
        "- [ ] 5. Aviso de valor crítico",
        "- [ ] 6. O que vai para a IA e o prompt dos insights",
        "- [ ] 7. Guardrails (termos proibidos e conferências)",
        "- [ ] 8. Exemplos de insights",
        "- [ ] 9. Perguntas abertas",
        "",
        "Revisor: ______________________  Registro profissional: ______________  Data: ____/____/______",
        "",
        f"## 1. Estado de cada resultado (regras v{rules.version})",
        "",
        "- Faixa usada: a do laudo; sem ela, a geral do catálogo para o sexo e a idade da pessoa; sem nenhuma, o "
        'resultado fica **Sem faixa** (nunca "normal").',
        '- Largura da faixa `W`: alto menos baixo; numa faixa de um lado só ("abaixo de 130"), o próprio limite.',
        "- **Crítico:** no limite crítico do catálogo ou além dele (sempre do catálogo, nunca do laudo).",
        f"- **Atenção:** fora da faixa por até {_n(s.abnormal_margin * 100)}% de `W`; ou dentro da faixa, a menos de "
        f"{_n(s.near_limit_margin * 100)}% de `W` de um limite e com a tendência indo na direção dele.",
        f"- **Alterado:** fora da faixa por mais de {_n(s.abnormal_margin * 100)}% de `W`.",
        "- Valor com `<` ou `>`: só ganha estado se todos os valores possíveis derem o mesmo estado.",
        "",
        "## 2. Tendência",
        "",
        "- Com 3 coletas ou mais, inclinação de Theil-Sen; com 2, a reta entre elas.",
        f"- **Estável:** variação no período menor que {_n(t.stable_margin * 100)}% de `W`.",
        f"- Passo entre duas coletas menor que {_n(t.step_flat_margin * 100)}% de `W` não conta como subida "
        "nem descida.",
        f"- **Sinal para acompanhar:** {t.streak_min} coletas seguidas ou mais na mesma direção.",
        "",
        "## 3. Pontuação (0 a 100)",
        "",
        f"- Por resultado: 100 dentro da faixa; logo fora, {_n(sc.boundary)}; cai em linha reta até {_n(sc.quarter)} a "
        f"25% de `W` fora e até {_n(sc.far)} a 100% de `W` fora (e fica nela); crítico, {_n(sc.critical)}.",
        f"- Por exame: coletas dos últimos {sc.window_days} dias, com peso exp(-dias / {_n(sc.tau_days)}).",
        f"- Por categoria: média dos exames, com pelo menos {sc.min_analytes}; ajuste pela tendência de até "
        f"±{_n(sc.trend_adjust_max)} pontos.",
        f"- Geral: média das categorias, com pelo menos {sc.min_categories}; a tela mostra a cobertura.",
        f"- Pesos por relevância clínica: {weights}.",
        f"- Rótulo ao lado da nota (regras v{rules.version}): {labels}. A tela diz que a nota não é diagnóstico.",
        "- Interpretação a confirmar: um resultado em Atenção por tendência (dentro da faixa) pontua como logo fora "
        f"({_n(sc.boundary)}) e ainda entra no ajuste da tendência.",
        "",
        f"## 4. Catálogo ({len(catalog.analytes)} exames)",
        "",
        'Valores na unidade canônica. "Plausível" é o intervalo fisicamente possível: fora dele, o valor vai para a '
        "revisão da pessoa.",
        "",
        *_catalog(catalog),
        "## 5. Aviso de valor crítico",
        "",
        "Texto fixo, escrito por regra e nunca pela IA, no exame, na página do exame e na tela Insights:",
        "",
        f"> {CRITICAL_TEXT}",
        "",
        'Só na tela nesta fase (sem e-mail nem notificação). Rodapé fixo das telas: "Informação educativa. Não '
        'substitui avaliação médica."',
        "",
        f"## 6. O que vai para a IA e o prompt dos insights (`{ai.PROMPT_VERSION}`)",
        "",
        "Só com o consentimento `ai_insights` da pessoa. Vai um resumo sem identificação: nome do exame (do catálogo), "
        'valor, unidade, faixa, estado e tendência calculados por regra, "há N meses" no lugar das datas, a década da '
        "idade e o sexo só quando a faixa depende dele. Nada de nome, documento, laboratório, PDF ou texto do laudo.",
        "",
        "```text",
        prompt,
        "```",
        "",
        f"## 7. Guardrails (lista v{guardrails.VERSION})",
        "",
        "Conferências em código, na ordem; a primeira que falha descarta o insight: caracteres quebrados; o insight "
        "sobre um exame precisa citar esse exame; severidade no máximo a do pior estado citado (normal: informativo; "
        "atenção: atenção; alterado ou crítico: importante); termos proibidos (abaixo); nenhuma data exata; meses e "
        "números precisam bater com os resultados citados.",
        "",
        "Termos proibidos (expressões regulares, sem acentos e em minúsculas):",
        "",
        *_terms(),
        "",
        "## 8. Exemplos de insights",
        "",
        f"Resposta real do modelo para a série sintética (5 coletas, dia {TODAY.strftime('%d/%m/%Y')}), já aprovada "
        f"pelos guardrails. A avaliação completa, com o modelo juiz, está em `{EVALUATION}`.",
        "",
        *_examples(catalog, rules),
        "",
        "## 9. Perguntas abertas",
        "",
        '1. Os limites de 10% de `W` para Atenção e para "perto do limite" fazem sentido clínico? Algum exame '
        "precisa de margem própria?",
        "2. Os pesos por relevância clínica devem continuar todos iguais a 1? Quais exames devem pesar mais?",
        "3. Os limites críticos do catálogo estão adequados? Faltam exames que deveriam ter limite crítico?",
        "4. A severidade do insight hoje só não pode **exceder** o pior estado citado. Ela também deveria ter um "
        '**mínimo** (por exemplo, "importante" sempre que algum resultado citado estiver alterado)? Na avaliação, o '
        'modelo menor marcou "atenção" para resultados alterados.',
        "5. As palavras ao lado da nota (Ótimo, Bom, Atenção, Precisa de cuidado) e as faixas delas são "
        "adequadas, ou a tela deveria mostrar só o número?",
        '6. A lista de termos proibidos é conservadora (descarta "pode indicar", "deficiência"). Algum termo '
        "deveria sair ou entrar?",
        "7. As perguntas sugeridas para o médico são apropriadas? Há perguntas que não deveriam aparecer?",
        "8. Os textos de exemplo (seção 8) estão corretos, claros e sem alarme desnecessário?",
        "",
    ]
    return "\n".join(lines)


def write(catalog: Catalog, rules: Rules, path: Path = OUT) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(catalog, rules), encoding="utf-8")
    return path
