"""Registering model and dataset versions from a pipeline (register_version, CLI)."""

import json
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from compliance_graph.cli import app
from compliance_graph.config import PROJECT_ROOT
from compliance_graph.product.artifacts import (
    ArtifactError,
    ArtifactVersion,
    content_sha256,
    dump_registry,
    load_registry,
    register_version,
)

H1, H2 = "1" * 64, "2" * 64


def _registry(tmp_path: Path) -> Path:
    path = tmp_path / "artifacts.json"
    data = {
        "synthetic": True,
        "product": "P",
        "artifacts": [
            {"kind": "dataset", "key": "test-set", "version": "1", "released": "2026-01-10"},
            {
                "kind": "model",
                "key": "m",
                "name": "Classifier",
                "version": "1.0",
                "released": "2026-01-20",
                "sha256": H1,
                "evaluated_on": ["dataset:test-set@1"],
            },
        ],
        "described_by": [],
    }
    path.write_text(dump_registry(data), encoding="utf-8")
    return path


def _version(version: str, sha: str | None, released: str = "2026-11-01", **kw) -> ArtifactVersion:
    return ArtifactVersion.model_validate(
        {"kind": "model", "key": "m", "version": version, "released": released, "sha256": sha} | kw
    )


def test_layout_of_the_committed_registry_is_kept() -> None:
    path = PROJECT_ROOT / "data" / "product" / "doku-assistent" / "artifacts.json"
    text = path.read_text(encoding="utf-8")
    assert dump_registry(json.loads(text)) == text


def test_a_new_version_replaces_the_latest_one(tmp_path) -> None:
    path = _registry(tmp_path)
    result = register_version(path, _version("1.1", H2, change_note="retrained"))
    assert result.status == "added" and result.supersedes == "model:m@1.0"
    arts = {a.ref: a for a in load_registry(path, [])}
    assert arts["model:m@1.0"].valid_to == date(2026, 11, 1)
    assert arts["model:m@1.1"].name == "Classifier" and arts["model:m@1.1"].sha256 == H2
    third = register_version(path, _version("1.2", "3" * 64, released="2026-11-01"))
    assert third.supersedes == "model:m@1.1"  # a same-day retrain is a version of its own


def test_registering_twice_changes_nothing(tmp_path) -> None:
    path = _registry(tmp_path)
    register_version(path, _version("1.1", H2))
    before = path.read_bytes()
    assert register_version(path, _version("1.1", H2)).status == "unchanged"
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("version", "message"),
    [
        (_version("1.0", H2), "different content hash"),  # retrain under an old version
        (_version("1.1", H1), "same content hash"),  # unchanged weights under a new version
        (_version("1.1", H2, released="2026-01-01"), "released on or after"),
        (_version("1.1", H2, evaluated_on=["dataset:test-set@9"]), "not a registered dataset"),
        (_version("1.1", H2, supersedes="0.9"), "unknown version"),
    ],
)
def test_inconsistent_registrations_are_refused_and_leave_the_file(
    tmp_path, version, message
) -> None:
    path = _registry(tmp_path)
    before = path.read_bytes()
    with pytest.raises(ArtifactError, match=message):
        register_version(path, version)
    assert path.read_bytes() == before


def test_two_latest_versions_need_an_explicit_supersedes(tmp_path) -> None:
    path = _registry(tmp_path)
    register_version(path, _version("2.0", H2, released="2026-02-01"), infer_supersedes=False)
    with pytest.raises(ArtifactError, match="several latest versions"):
        register_version(path, _version("2.1", "3" * 64))
    assert register_version(path, _version("2.1", "3" * 64, supersedes="2.0")).status == "added"


def test_a_new_registry_needs_a_product_and_a_place_for_real_data(tmp_path) -> None:
    path = tmp_path / "new" / "artifacts.json"
    with pytest.raises(ArtifactError, match="give the product"):
        register_version(path, _version("1.0", H1))
    with pytest.raises(ArtifactError, match="real product"):
        register_version(path, _version("1.0", H1), product="Real")
    assert not path.exists()
    register_version(path, _version("1.0", H1), product="Real", allow_real=True)
    assert json.loads(path.read_text())["synthetic"] is False
    with pytest.raises(ArtifactError, match="registry of 'Real'"):
        register_version(path, _version("1.1", H2), product="Other", allow_real=True)


def test_directory_hash_covers_content_and_file_names(tmp_path) -> None:
    model = tmp_path / "model"
    (model / "sub").mkdir(parents=True)
    (model / "weights.bin").write_bytes(b"\x00\x01")
    (model / "sub" / "config.json").write_text("{}")
    first = content_sha256(model)
    assert first == content_sha256(model)  # deterministic
    (model / "weights.bin").write_bytes(b"\x00\x02")
    second = content_sha256(model)
    (model / "weights.bin").rename(model / "weights2.bin")
    assert len({first, second, content_sha256(model)}) == 3
    assert content_sha256(model / "sub" / "config.json") != content_sha256(model)


def test_cli_registers_a_retrain_from_its_weights(tmp_path) -> None:
    path = _registry(tmp_path)
    weights = tmp_path / "weights.bin"
    weights.write_bytes(b"retrained on friday")
    args = ["product", "register-artifact", "--registry", str(path), "--kind", "model"]
    args += ["--key", "m", "--version", "1.1", "--content", str(weights)]
    args += ["--released", "2026-11-27", "--evaluated-on", "dataset:test-set@1"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "replaces model:m@1.0" in result.output
    entry = json.loads(path.read_text())["artifacts"][-1]
    assert entry["sha256"] == content_sha256(weights)
    assert entry["evaluated_on"] == ["dataset:test-set@1"]
    again = CliRunner().invoke(app, args)
    assert again.exit_code == 0 and "nothing changed" in again.output
    weights.write_bytes(b"retrained again, same version number")
    clash = CliRunner().invoke(app, args)
    assert clash.exit_code == 1 and "different content hash" in clash.output
