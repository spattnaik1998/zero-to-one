"""Keep the review artifacts aligned without requiring SQL Server in public CI."""
import re

from research_data.database import scripts
from research_data.design.dictionary import HERE, SQL, render


def test_dictionary_matches_ddl():
    assert (HERE / "dictionary.md").read_text(encoding="utf8") == render()
    tables = re.findall(r"CREATE TABLE ([\w.]+)", SQL)
    assert len(set(tables)) == 31
    for table in tables:
        assert f"## {table}\n" in render()


def test_deployed_schema_matches_reviewed_design():
    # Preserve the independent fingerprint of the original reviewed DDL.
    _, _, digest, deployed = scripts()[1]
    assert digest == "2544de1ec50988918065dbad753b5534161e4e42b5be603e39beaa0b8f30f148"
    assert deployed == SQL
    assert "COMMIT TRANSACTION" not in SQL.upper()


def test_all_source_grains_have_version_and_position():
    bodies = re.findall(r"CREATE TABLE raw\.\w+ \((.*?)\n\);", SQL, re.S)
    assert len(bodies) == 12
    for body in bodies:
        assert "REFERENCES ingest.parsed_asset(parse_id)" in body
        assert "PRIMARY KEY (parse_id, row_no" in body
