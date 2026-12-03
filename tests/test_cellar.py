import json

import httpx
import pytest

from compliance_graph.sources import cellar


def sparql_response(rows: list[dict[str, str]]) -> httpx.Response:
    bindings = [{k: {"type": "literal", "value": v} for k, v in row.items()} for row in rows]
    return httpx.Response(200, json={"results": {"bindings": bindings}})


def make_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_consolidated_versions_keep_only_own_consolidations() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert '"32024R1689"^^' in request.url.params["query"]
        return sparql_response(
            [
                {"celex": "02024R1689-20260727"},
                {"celex": "02018R1139-20260802"},  # an act the AI Act amended
                {"celex": "02024R1689-20240712"},
            ]
        )

    with make_client(handler) as client:
        assert cellar.consolidated_versions(client, "32024R1689") == [
            "02024R1689-20240712",
            "02024R1689-20260727",
        ]
        assert cellar.latest_consolidated(client, "32024R1689") == "02024R1689-20260727"


def test_no_consolidated_version_is_an_error() -> None:
    with make_client(lambda r: sparql_response([])) as client, pytest.raises(cellar.SourceError):
        cellar.latest_consolidated(client, "32024R1689")


@pytest.mark.parametrize("bad", ["", "2024/1689", '32024R1689" } DROP', "32024R1689-2026"])
def test_celex_is_validated_before_it_reaches_a_query(bad: str) -> None:
    with pytest.raises(cellar.SourceError):
        cellar.validate_celex(bad)


def test_download_stores_document_with_provenance(tmp_path) -> None:
    body = b"<html xmlns='http://www.w3.org/1999/xhtml'><body/></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "publications.europa.eu" and "sparql" in request.url.path:
            query = request.url.params["query"]
            if "amends" in query:
                return sparql_response(
                    [{"celex": "32026R1744", "rel": "amends", "date": "2026-07-08", "title": "X"}]
                )
            return sparql_response([{"title": "Regulation (EU) 2024/1689"}])
        assert request.headers["Accept"] == "application/xhtml+xml"
        return httpx.Response(
            200, content=body, headers={"content-type": "application/xhtml+xml;charset=UTF-8"}
        )

    with make_client(handler) as client:
        meta = cellar.download(client, "02024R1689-20260727", "32024R1689", tmp_path)

    assert meta.source_url.endswith("CELEX:02024R1689-20260727")
    assert [a.celex for a in meta.amending_acts] == ["32026R1744"]
    content, loaded = cellar.load_raw(tmp_path, "02024R1689-20260727")
    assert content == body and loaded.sha256 == meta.sha256

    (tmp_path / "02024R1689-20260727.xhtml").write_bytes(body + b" ")
    with pytest.raises(cellar.SourceError, match="Checksum"):
        cellar.load_raw(tmp_path, "02024R1689-20260727")


def test_non_xhtml_response_is_rejected(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, content=b"", headers={"content-type": "text/html"})

    with make_client(handler) as client, pytest.raises(cellar.SourceError):
        cellar.download(client, "02024R1689-20260727", "32024R1689", tmp_path)
    assert json.dumps([p.name for p in tmp_path.iterdir()]) == "[]"
