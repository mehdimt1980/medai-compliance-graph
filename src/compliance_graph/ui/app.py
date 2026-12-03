"""Streamlit UI over the compliance graph. Start with `uv run cgraph ui`.

Everything is read-only except the Review page, whose buttons are disabled unless
CGRAPH_UI_ALLOW_REVIEW=true. Every page carries the research-prototype disclaimer.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from compliance_graph.config import get_settings
from compliance_graph.ui import data, views

SETTINGS = get_settings()
DB = SETTINGS.neo4j_database
STATUSES = list(views.STATUS_COLOURS)


# --- shared resources ----------------------------------------------------------------------


@st.cache_resource
def driver():
    from compliance_graph.graph.db import make_driver

    return make_driver(SETTINGS)


@st.cache_resource(show_spinner="Loading the embedding model…")
def embedder():
    from compliance_graph.evaluation.embeddings import E5Embedder

    return E5Embedder(SETTINGS.embedding_model, cache_dir=SETTINGS.data_dir.parent / "models")


@st.cache_data(ttl=60, show_spinner=False)
def as_of_answer(assessment_id: str, day: date):
    from compliance_graph.analysis.asof import answer_as_of
    from compliance_graph.legal.applicability import load_rules

    rules = load_rules(SETTINGS.data_dir / "legal" / "application_rules.json")
    return answer_as_of(driver(), DB, assessment_id, day, rules)


def matrix_xlsx(assessment_id: str, day: date) -> bytes:
    import io

    from compliance_graph.analysis.matrix import build_matrix, write_xlsx
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.legal.applicability import load_rules

    rules = load_rules(SETTINGS.data_dir / "legal" / "application_rules.json")
    matrix = build_matrix(driver(), DB, assessment_id, day, rules, git_rev())
    buffer = io.BytesIO()
    write_xlsx(matrix, buffer)
    return buffer.getvalue()


@st.cache_data(ttl=60, show_spinner=False)
def neighbourhood(uid: str):
    return data.requirement_neighbourhood(driver(), DB, uid)


def assessment_files() -> dict[str, object]:
    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.product.assessment import load_assessment
    from compliance_graph.product.documents import real_documents_allowed

    found = {}
    for path in sorted(SETTINGS.product_dir.glob("assessment*.json")):
        a = load_assessment(path, real_documents_allowed(SETTINGS.product_dir, PROJECT_ROOT))
        found[a.id] = a
    return found


def disclaimer() -> None:
    st.info(views.DISCLAIMER, icon=":material/gavel:")


def show_requirement(uid: str) -> None:
    n = neighbourhood(uid)
    if n is None:
        st.warning("Requirement not found.")
        return
    left, right = st.columns(2)
    with left:
        st.markdown(f"**{n['regulation']} {n['provision']}** · `{n['id']}`")
        st.markdown(f"> {n['statement']}")
        st.markdown(
            f"Actor **{n['actor']}** (basis: {n['actor_basis'] or 'explicit in the text'}) · "
            f"modality **{n['modality']}** · review status **{n['review_status']}**"
        )
        st.caption(
            f"Text version {n['text_version']} ({n['version_kind']}), retrieved "
            f"{(n['retrieved_at'] or '')[:10]} from [the Publications Office]({n['source_url']}). "
            f"Extracted by {n['produced_by'] or n['method']}."
        )
    with right:
        st.markdown("**Provision text** (extracted quote in bold)")
        st.markdown(views.highlight(n["provision_text"] or "", n["source_quote"]))
    st.graphviz_chart(views.neighbourhood_dot(n), width="stretch")
    for e in n["evidence"]:
        if e["copied"]:
            continue
        flag = "" if e["current"] else " · superseded version"
        with st.expander(f"Evidence: {e['label']} {e['heading']} — {e['strength']}{flag}"):
            if e["quote"]:
                st.markdown(f"> {e['quote']}")
            st.markdown(f"*{e['rationale'] or ''}*")
            st.caption(f"`{e['id']}` · link status {e['status']}")


# --- pages ----------------------------------------------------------------------------------


def overview() -> None:
    st.title("MedAI Compliance Graph")
    st.markdown(
        "A knowledge graph of the **EU AI Act** (Regulation (EU) 2024/1689, as amended) and the "
        "**MDR** (Regulation (EU) 2017/745), with the synthetic technical file of "
        "**Doku-Assistent**, a clinical voice-to-documentation prototype. It shows which "
        "requirements the file evidences, where it does not, and why."
    )
    disclaimer()
    counts = data.graph_counts(driver(), DB)
    cols = st.columns(4)
    for i, (label, value) in enumerate(counts.items()):
        cols[i % 4].metric(label, f"{value:,}", border=True)

    st.subheader("Assessments")
    for a in data.assessments(driver(), DB):
        with st.expander(f"{a['id']} — {a['question']}", expanded=a["id"] == "ASM-DA-001"):
            st.markdown("**Assumptions**")
            st.markdown("\n".join(f"- {x}" for x in a["assumptions"]))
            st.markdown(f"**Conclusion.** {a['conclusion']}")
            answer = as_of_answer(a["id"], date.today())
            counts = views.status_counts([r.status for r in answer.requirements])
            st.bar_chart(
                pd.DataFrame({"requirements": counts}).loc[STATUSES],
                horizontal=True,
                sort=False,
                color="#0d6efd",
                height=220,
            )

    st.subheader("Model and dataset versions")
    st.caption(
        "Sections that report results for a specific version become stale evidence when that "
        "version is replaced."
    )
    rows = data.artifacts(driver(), DB)
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.write("No model/dataset registry loaded.")

    st.subheader("Regulation texts")
    st.dataframe(
        pd.DataFrame(data.regulation_versions(driver(), DB)),
        hide_index=True,
        column_config={"source_url": st.column_config.LinkColumn("source")},
    )
    with st.expander("Review state (what a human has confirmed)"):
        st.dataframe(
            pd.DataFrame(
                sorted(data.review_counts(driver(), DB).items()), columns=["item", "count"]
            ),
            hide_index=True,
        )


def gaps() -> None:
    st.title("Gap analysis")
    disclaimer()
    ids = [a["id"] for a in data.assessments(driver(), DB)]
    c1, c2 = st.columns([2, 1])
    assessment = c1.selectbox("Assessment", ids, index=ids.index("ASM-DA-001"))
    day = c2.date_input(
        "As of",
        value=date.today(),
        min_value=date(2024, 8, 1),
        max_value=date(2030, 12, 31),
        help="Law in force and documents valid on this date",
    )
    answer = as_of_answer(assessment, day)

    a, b = st.columns(2)
    with a:
        st.markdown("**Law in force**")
        st.dataframe(
            pd.DataFrame([v.model_dump() for v in answer.versions])[
                ["regulation", "celex", "kind", "valid_from"]
            ],
            hide_index=True,
        )
    with b:
        st.markdown("**Technical file on that date**")
        st.dataframe(
            pd.DataFrame([d.model_dump() for d in answer.documents])[
                ["id", "title", "version", "valid_from"]
            ],
            hide_index=True,
        )
    app = answer.applicability
    if app is not None:
        text = (
            f"**{app.condition}** — applies from **{app.applies_from}** "
            f"({app.provision}, rule `{app.rule_id}`): “{app.quote}”"
        )
        (st.success if app.applies else st.warning)(
            ("Applies on this date. " if app.applies else "Does not apply yet on this date. ")
            + text,
            icon=":material/event:",
        )

    statuses = [r.status for r in answer.requirements]
    counts = views.status_counts(statuses)
    cols = st.columns(len(counts))
    for col, (status, n) in zip(cols, counts.items(), strict=True):
        col.metric(status.replace("_", " "), n, help=views.STATUS_HELP[status], border=True)

    st.download_button(
        "Download traceability matrix (Excel)",
        data=lambda: matrix_xlsx(assessment, day),
        file_name=f"traceability_{assessment}_{day.isoformat()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:",
        on_click="ignore",
        help="Requirement → legal text → evidence → status, with columns for the reviewer.",
    )

    shown = st.multiselect(
        "Show", STATUSES, default=["gap", "outdated", "partial"], format_func=str
    )
    extra = {
        r.status.uid: {"law then": r.law, "applies then": r.applies} for r in answer.requirements
    }
    rows = [r for r in views.status_rows(statuses, extra) if r["status"] in shown]
    if not rows:
        st.write("No requirements with these statuses.")
        return
    frame = pd.DataFrame(rows)
    styled = frame.style.map(
        lambda v: f"background-color: {views.STATUS_COLOURS.get(v, '')}", subset=["status"]
    )
    st.caption("Select a row to see the requirement, its provision and its evidence as a graph.")
    event = st.dataframe(
        styled,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        column_config={"statement": st.column_config.TextColumn(width="large")},
        key=f"gaps-{assessment}-{day}",
    )
    selected = event.selection.rows if event else []
    if selected:
        st.divider()
        show_requirement(frame.iloc[selected[0]]["id"])

    from compliance_graph.analysis.gaps import contradictions

    product = next(a["product"] for a in data.assessments(driver(), DB) if a["id"] == assessment)
    found = contradictions(driver(), DB, product)
    if found:
        st.subheader("Contradictions between current documents")
        for c in found:
            with st.expander(f"{c.a_label} ↔ {c.b_label} ({c.status})", expanded=True):
                st.markdown(f"**{c.a_label}:** “{c.quote_a}”")
                st.markdown(f"**{c.b_label}:** “{c.quote_b}”")
                st.markdown(f"*{c.rationale}*")
                st.caption(f"Proposed by {c.model}")


def what_if() -> None:
    from compliance_graph.product.compare import compare_assessments

    st.title("What if the intended purpose changes?")
    disclaimer()
    files = assessment_files()
    ids = sorted(files)
    c1, c2 = st.columns(2)
    a_id = c1.selectbox("Baseline", ids, index=0)
    b_id = c2.selectbox("What-if", ids, index=min(1, len(ids) - 1))
    if a_id == b_id:
        st.write("Choose two different assessments.")
        return
    cmp = compare_assessments(driver(), DB, files[a_id], files[b_id])
    left, right = st.columns(2)
    for col, a, counts in ((left, cmp.a, cmp.status_a), (right, cmp.b, cmp.status_b)):
        with col:
            st.subheader(a.id)
            st.markdown(f"*{a.question}*")
            st.markdown("**Assumptions**\n" + "\n".join(f"- {x}" for x in a.assumptions))
            st.markdown(f"**Conclusion.** {a.conclusion}")
            st.dataframe(
                pd.DataFrame({"requirements": {s: counts.get(s, 0) for s in STATUSES}}),
                width="content",
            )
    st.subheader("What changes")
    c1, c2 = st.columns(2)
    c1.markdown(
        f"**Cited only by {cmp.b.id}**\n" + "\n".join(f"- {x}" for x in cmp.cites_only_b or ["–"])
    )
    c2.markdown(
        f"**Scope added in {cmp.b.id}**\n" + "\n".join(f"- {x}" for x in cmp.scope_only_b or ["–"])
    )
    if cmp.status_changes:
        st.dataframe(
            pd.DataFrame(cmp.status_changes, columns=["requirement", cmp.a.id, cmp.b.id]),
            hide_index=True,
        )


def search() -> None:
    from compliance_graph.tools import catalog

    st.title("Semantic search")
    st.markdown(
        "Search requirements and technical-file sections by meaning. Each hit comes with its "
        "graph neighbourhood (the `semantic_search` tool the agent uses)."
    )
    disclaimer()
    query = st.text_input("Question", "what happens when a component crashes")
    c1, c2 = st.columns(2)
    scope = c1.radio("Search", ["both", "requirements", "sections"], horizontal=True)
    mode = c2.radio("Method", ["hybrid", "vector", "fulltext"], horizontal=True)
    if len(query.strip()) < 2:
        return
    if mode != "fulltext":
        catalog.set_embedder(embedder())
    rows = catalog.call_tool(
        driver(), DB, "semantic_search", {"query": query, "scope": scope, "mode": mode}
    )
    for row in rows:
        if row["kind"] == "requirement":
            title = f"Requirement · {row['regulation']} {row['provision']} — {row['statement']}"
        else:
            flag = "" if row["current"] else f" (superseded by {row['superseded_by']})"
            title = f"Section · {row['label']} {row['heading']}{flag}"
        with st.expander(f"{title[:160]}  ·  score {row['score']}"):
            st.caption(f"`{row['id']}` · found by {', '.join(row['found_by'])}")
            if row["kind"] == "requirement":
                show_requirement(row["id"])
            else:
                st.markdown(row["text"] + "…")
                if row["evidences"]:
                    st.markdown("**Proposed as evidence for**")
                    st.markdown(
                        "\n".join(
                            f"- {e['provision']} ({e['strength']}) · `{e['id']}`"
                            for e in row["evidences"]
                        )
                    )


def ask() -> None:
    st.title("Ask the graph")
    st.markdown(
        "A tool-calling agent answers from the read-only graph tools only and must cite ids the "
        "tools returned; ungrounded answers are rejected. Each question calls the chosen model's "
        "API (cost) — or a local Ollama model."
    )
    disclaimer()
    options = []
    if SETTINGS.openai_api_key:
        options.append("openai")
    if SETTINGS.anthropic_api_key:
        options.append("anthropic")
    options.append("ollama")
    provider = st.selectbox("Model provider", options)
    st.session_state.setdefault("chat", [])
    for turn in st.session_state.chat:
        with st.chat_message("user"):
            st.write(turn["question"])
        with st.chat_message("assistant"):
            _render_answer(turn)
    question = st.chat_input("e.g. Which AI Act requirements have no evidence in the file?")
    if not question:
        return
    from compliance_graph.agent import AgentError, run_agent
    from compliance_graph.providers.base import ProviderError
    from compliance_graph.providers.tools import make_tool_provider
    from compliance_graph.tools import catalog

    catalog.set_embedder(embedder())
    with st.chat_message("user"):
        st.write(question)
    with st.chat_message("assistant"), st.spinner("Querying the graph…"):
        try:
            result = run_agent(question, make_tool_provider(SETTINGS, provider), driver(), DB)
            turn = {
                "question": question,
                "answer": result.answer.answer,
                "citations": result.answer.citations,
                "insufficient": result.answer.insufficient_evidence,
                "tools": [(e.name, e.arguments, e.rows, e.error) for e in result.tool_log],
            }
        except (AgentError, ProviderError) as exc:
            turn = {"question": question, "error": str(exc)}
        st.session_state.chat.append(turn)
        _render_answer(turn)


def _render_answer(turn: dict) -> None:
    if "error" in turn:
        st.error(turn["error"])
        return
    if turn["insufficient"]:
        st.warning("The graph does not hold enough evidence to answer this fully.")
    st.markdown(turn["answer"])
    st.caption(views.DISCLAIMER)
    if turn["citations"]:
        st.markdown("**Sources:** " + ", ".join(f"`{c}`" for c in turn["citations"]))
    with st.expander(f"Tool calls ({len(turn['tools'])})"):
        for name, args, rows, error in turn["tools"]:
            st.markdown(f"- `{name}` {args} → {error or f'{rows} rows'}")


def review() -> None:
    from compliance_graph.review.links import decide_link, fetch_links

    st.title("Review proposed links")
    disclaimer()
    allowed = SETTINGS.ui_allow_review
    if not allowed:
        st.warning(
            "Read-only mode. Decisions write ReviewEvents to the graph; to enable the buttons "
            "set `CGRAPH_UI_ALLOW_REVIEW=true` in `.env` and restart.",
            icon=":material/lock:",
        )
    c1, c2 = st.columns(2)
    kind = c1.radio("Links", ["evidence", "contradiction", "overlap"], horizontal=True)
    reviewer = c2.text_input("Reviewer", SETTINGS.reviewer or "", disabled=not allowed)
    items = fetch_links(driver(), DB, kind, limit=25)
    st.caption(f"{len(items)} proposed {kind} link(s) shown (max 25).")

    def decide(item, decision: str) -> None:
        decide_link(driver(), DB, item, decision, reviewer)  # type: ignore[arg-type]
        st.cache_data.clear()
        st.toast(f"{decision}: {item.source}")

    for i, item in enumerate(items):
        with st.container(border=True):
            st.markdown(f"**{item.target}**")
            st.markdown(f"{item.source} · *{item.label}* · proposed by {item.proposed_by}")
            st.markdown(views.highlight(item.source_text, item.quote))
            if item.rationale:
                st.caption(item.rationale)
            b1, b2, _ = st.columns([1, 1, 6])
            disabled = not (allowed and reviewer.strip())
            b1.button(
                "Accept", key=f"a{i}", disabled=disabled, on_click=decide, args=(item, "accepted")
            )
            b2.button(
                "Reject", key=f"r{i}", disabled=disabled, on_click=decide, args=(item, "rejected")
            )


def evaluations() -> None:
    st.title("Evaluations")
    disclaimer()
    report = SETTINGS.evals_dir / "REPORT.md"
    if report.exists():
        st.markdown(report.read_text(encoding="utf-8"))
    else:
        st.write("No evals/REPORT.md yet.")


def main() -> None:
    st.set_page_config(
        page_title="MedAI Compliance Graph", page_icon=":material/hub:", layout="wide"
    )
    pages = [
        st.Page(overview, title="Overview", icon=":material/home:", default=True),
        st.Page(gaps, title="Gap analysis", icon=":material/rule:"),
        st.Page(what_if, title="What-if", icon=":material/compare_arrows:"),
        st.Page(search, title="Semantic search", icon=":material/search:"),
        st.Page(ask, title="Ask the graph", icon=":material/forum:"),
        st.Page(review, title="Review", icon=":material/fact_check:"),
        st.Page(evaluations, title="Evaluations", icon=":material/analytics:"),
    ]
    st.sidebar.caption("Research prototype · not legal advice")
    st.navigation(pages).run()


main()
