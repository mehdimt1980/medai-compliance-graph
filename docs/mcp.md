# MCP server

`cgraph mcp` serves the read-only graph tools over the Model Context Protocol (stdio), using
the official MCP Python SDK. Any MCP client can then act as the compliance agent.

> Research prototype, not legal or regulatory advice. Answers must cite the ids returned by
> the tools; check them against the stored provisions and documents.

## Connect a client

Neo4j must be running (`docker compose up -d`) and `.env` must contain the Neo4j password.

Claude Code:

```bash
claude mcp add medai-compliance-graph -- uv --directory /path/to/medai-compliance-graph run cgraph mcp
```

Claude Desktop or another client (`mcpServers` configuration):

```json
{
  "mcpServers": {
    "medai-compliance-graph": {
      "command": "uv",
      "args": ["--directory", "/path/to/medai-compliance-graph", "run", "cgraph", "mcp"]
    }
  }
}
```

## Tools

| Tool | What it returns |
|---|---|
| `search_provisions` | Full-text search over the current AI Act and MDR provision texts |
| `semantic_search` | Requirements and technical-file sections by meaning (embeddings + full text), each with its provision, evidence and overlaps; needs `uv sync --extra embeddings` except in `fulltext` mode |
| `get_provision` | One provision, current or as in force on a date, with source and amendment markers |
| `list_requirements` | Extracted requirements by regulation, provision prefix and actor |
| `get_requirement` | Provenance of one requirement (quote, text version, actor basis, producer, review) |
| `assessment_status` | Evidence status of an assessment's requirements, optionally as of a date |
| `get_assessment` | An assessment's assumptions, reasoning, conclusion and citations |
| `contradictions` | Proposed contradictions in the current technical documents |
| `overlaps` | AI Act requirements overlapping MDR requirements |
| `applicability` | Whether the AI Act requirements apply on a date, per the text in force then |
| `version_changes` | Changed, added and removed provisions between text versions, with reasons |
| `artifact_versions` | Model and dataset versions: release dates, what replaced them, the dataset a model was evaluated on, and the sections that state results for that exact version |
| `read_cypher` | Guarded read-only Cypher for questions the other tools do not cover |

Resource template: `provision://{regulation}/{canonical_id}`, e.g.
`provision://mdr/anx_VIII.sec_6.3` (MDR Rule 11).

## Security model

- Every tool has a closed JSON schema (no extra fields) and Pydantic validation before any
  query runs; catalog tools run fixed, parameterised Cypher. Model input never becomes query
  text, except in `read_cypher`.
- `read_cypher` passes three independent layers: static checks (one statement; no write or
  admin clauses; no `LOAD CSV`, which reads files and URLs although Neo4j classifies it as a
  read; no APOC or `dbms` procedures; only allow-listed procedures), `EXPLAIN` must classify the
  query as read-only, and execution in a read transaction, where Neo4j itself rejects writes.
  Results are capped at 200 rows and 10 seconds. A test disables the static layer and shows the
  other two still stop writes.
- Tools are annotated `readOnlyHint` / non-destructive. Tool output is labelled as data, not
  instructions, because provision text and document sections are untrusted input for a model.
- Limits: Neo4j Community Edition has no role-based users, so the server uses the same database
  account as the ingestion pipeline; read-only access is enforced by the server's transaction
  mode and the guard, not by a separate database role. In an enterprise deployment, run the
  server with a reader-role account as well.

## Verified over stdio

A scripted client (`mcp.Client` with `StdioServerParameters`, launching `uv run cgraph mcp`
as a subprocess) listed the 11 tools, got `applies_from: 2028-08-02, applies_on_date: false`
from `applicability` for 2027-09-01, received a tool error for
`read_cypher("MATCH (n) DETACH DELETE n")` ("write or admin clauses are not allowed"), and read
`provision://mdr/anx_VIII.sec_6.3` (heading "Rule 11"). The in-process variant of this check
is part of the test suite (`tests/test_mcp_server.py`).
