"""`cgraph agent ...` and `cgraph mcp`: the compliance Q&A agent and the MCP server (Phase 4)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

agent_app = typer.Typer(
    help="Compliance Q&A agent over the read-only graph tools.", no_args_is_help=True
)


def _settings():
    from compliance_graph.config import get_settings

    return get_settings()


@agent_app.command("ask")
def ask(
    question: Annotated[str, typer.Argument(help="Question in natural language")],
    provider: Annotated[str | None, typer.Option(help="anthropic, openai or ollama")] = None,
) -> None:
    """Answer one question with tool calls; prints the answer, sources and tool log."""
    from compliance_graph.agent import run_agent
    from compliance_graph.graph.db import open_driver
    from compliance_graph.providers.tools import make_tool_provider

    settings = _settings()
    llm = make_tool_provider(settings, provider)
    with open_driver(settings) as driver:
        result = run_agent(question, llm, driver, settings.neo4j_database)
    typer.echo(result.render())
    for entry in result.tool_log:
        status = f"error: {entry.error}" if entry.error else f"{entry.rows} rows"
        typer.echo(f"  [tool] {entry.name} {json.dumps(entry.arguments)} -> {status}", err=True)


@agent_app.command("tool")
def tool(
    name: Annotated[str, typer.Argument(help="Tool name from the catalog")],
    arguments: Annotated[str, typer.Argument(help="Tool input as JSON")] = "{}",
    session: Annotated[
        str | None, typer.Option(help="Log the call and its ids under this session id")
    ] = None,
) -> None:
    """Call one graph tool and print its rows as JSON (the agent's and MCP's tool layer).

    With --session, every id returned is logged so that answers written outside the CLI (e.g.
    by an agent session) can be checked for grounding with `cgraph agent check`.
    """
    from compliance_graph.graph.db import open_driver
    from compliance_graph.tools.catalog import ToolError, call_tool, cited_ids
    from compliance_graph.tools.guard import CypherRejectedError

    settings = _settings()
    try:
        args = json.loads(arguments)
        with open_driver(settings) as driver:
            rows = call_tool(driver, settings.neo4j_database, name, args)
        error = None
    except (ToolError, CypherRejectedError, json.JSONDecodeError) as exc:
        rows, error = [], str(exc)
    if session:
        log = settings.data_dir / "agent" / "tool_log.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "session": session,
            "at": datetime.now(UTC).isoformat(),
            "tool": name,
            "arguments": arguments,
            "rows": len(rows),
            "error": error,
            "ids": sorted(cited_ids(rows)),
        }
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    if error:
        typer.echo(json.dumps({"error": error}))
        raise typer.Exit(1)
    typer.echo(json.dumps({"rows": rows}, ensure_ascii=False, default=str, indent=1))


@agent_app.command("eval")
def eval_agent(
    provider: Annotated[str | None, typer.Option(help="anthropic, openai or ollama")] = None,
    answers: Annotated[
        Path | None,
        typer.Option(help="Score answers written outside the CLI (agent sessions) instead"),
    ] = None,
    answers_source: Annotated[str, typer.Option(help="Who produced --answers")] = (
        "claude-code-agent"
    ),
    answers_model: Annotated[str | None, typer.Option(help="Model behind --answers")] = None,
) -> None:
    """Run (or score) the agent on evals/gold/agent_questions.json; writes a report."""
    from compliance_graph.evaluation.agent import (
        AgentAnswer,
        load_questions,
        render,
        score,
        session_ids,
    )
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    questions = load_questions(settings.evals_dir / "gold" / "agent_questions.json")
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        before = _counts(driver, db)
        if answers is not None:
            if not answers_model:
                raise typer.BadParameter("--answers-model is required with --answers")
            data = json.loads(answers.read_text(encoding="utf-8"))
            log = settings.data_dir / "agent" / "tool_log.jsonl"
            produced = []
            for q in questions:
                item = data.get(q.id)
                if item is None:
                    produced.append(AgentAnswer.failed(q.id, "no answer"))
                    continue
                produced.append(
                    AgentAnswer(
                        question_id=q.id,
                        answer=item["answer"],
                        citations=item.get("citations", []),
                        insufficient_evidence=item.get("insufficient_evidence", False),
                        available_ids=session_ids(log, item.get("session", q.id)),
                        tool_calls=item.get("tool_calls", []),
                    )
                )
            label = f"{answers_source}:{answers_model}"
        else:
            from compliance_graph.agent import AgentError, run_agent
            from compliance_graph.providers.base import ProviderError
            from compliance_graph.providers.tools import make_tool_provider

            llm = make_tool_provider(settings, provider)
            label = f"{llm.name}:{llm.model}"
            produced = []
            for q in questions:
                try:
                    r = run_agent(q.question, llm, driver, db)
                    produced.append(
                        AgentAnswer(
                            question_id=q.id,
                            answer=r.answer.answer,
                            citations=r.answer.citations,
                            insufficient_evidence=r.answer.insufficient_evidence,
                            available_ids=sorted(r.available_ids),
                            tool_calls=[e.name for e in r.tool_log],
                        )
                    )
                except (AgentError, ProviderError) as exc:
                    produced.append(AgentAnswer.failed(q.id, str(exc)))
                typer.echo(f"  {q.id} done", err=True)
        after = _counts(driver, db)
    results = score(questions, produced)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M")
    out = settings.evals_dir / "results" / f"{stamp}_agent.md"
    out.write_text(
        render(
            results,
            label,
            git_rev(),
            graph_unchanged=None if answers is not None else before == after,
        ),
        encoding="utf-8",
    )
    (out.with_suffix(".json")).write_text(
        json.dumps(
            {
                "agent": label,
                "scores": [r.model_dump() for r in results],
                # The answers themselves, so every score can be checked against the text.
                "answers": [a.model_dump() for a in produced],
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    passed = sum(r.passed for r in results)
    typer.echo(f"{passed}/{len(results)} questions passed; graph unchanged: {before == after}")
    typer.echo(f"-> {out.relative_to(settings.data_dir.parent)}")


@agent_app.command("eval-retrieval")
def eval_retrieval() -> None:
    """Compare semantic_search modes with full-text provision search on paraphrased questions
    (evals/gold/retrieval_questions.json); writes a report. No LLM involved."""
    from compliance_graph.evaluation.retrieval import load_questions, render, run
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.graph.db import open_driver
    from compliance_graph.tools.catalog import call_tool

    settings = _settings()
    questions = load_questions(settings.evals_dir / "gold" / "retrieval_questions.json")
    with open_driver(settings) as driver:
        results = run(
            questions,
            lambda name, args: call_tool(driver, settings.neo4j_database, name, args),
        )
    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M")
    out = settings.evals_dir / "results" / f"{stamp}_retrieval.md"
    out.write_text(
        render(questions, results, settings.embedding_model, git_rev()), encoding="utf-8"
    )
    typer.echo(f"-> {out.relative_to(settings.data_dir.parent)}")


def _counts(driver, database: str) -> tuple[int, int]:
    records, _, _ = driver.execute_query(
        "MATCH (n) WITH count(n) AS n MATCH ()-[r]->() RETURN n, count(r) AS r",
        database_=database,
    )
    return records[0]["n"], records[0]["r"]


def new_session_id() -> str:
    return f"s_{uuid.uuid4().hex[:8]}"
