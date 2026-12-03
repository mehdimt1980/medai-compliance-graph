import pytest

from compliance_graph.graph.schema import UNIQUE_KEYS, schema_statements


def test_every_statement_is_idempotent() -> None:
    for statement in schema_statements(768):
        assert "IF NOT EXISTS" in statement


def test_one_uniqueness_constraint_per_key() -> None:
    constraints = [s for s in schema_statements(768) if s.startswith("CREATE CONSTRAINT")]
    assert len(constraints) == len(UNIQUE_KEYS)


def test_vector_index_uses_configured_dimension() -> None:
    vector = [s for s in schema_statements(384) if "VECTOR INDEX" in s]
    assert len(vector) == 2
    assert all("`vector.dimensions`: 384" in v for v in vector)


@pytest.mark.parametrize("bad", [0, -1, 10_000, "768"])
def test_invalid_embedding_dimension_is_rejected(bad: object) -> None:
    with pytest.raises(ValueError):
        schema_statements(bad)  # type: ignore[arg-type]
