from pathlib import Path
from unittest.mock import Mock

import pytest

from common.sql import split_sql_statements
from scripts import run_sql_file


def test_split_sql_ignores_semicolons_in_quotes_and_comments() -> None:
    sql = """
    -- ignored ; comment
    INSERT INTO demo VALUES ('semi;colon', "double;quote", `odd;name`);
    /* block ; comment */
    SELECT 'O''Brien', 'escaped\\';value';
    """

    statements = split_sql_statements(sql)

    assert len(statements) == 2
    assert "'semi;colon'" in statements[0]
    assert "'escaped\\';value'" in statements[1]
    assert "comment" not in " ".join(statements)


@pytest.mark.parametrize(
    "sql",
    ["SELECT 'unterminated", "SELECT 1 /* unterminated"],
)
def test_split_sql_rejects_unterminated_text(sql: str) -> None:
    with pytest.raises(ValueError, match="unterminated"):
        split_sql_statements(sql)


def test_run_sql_file_executes_in_order_as_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "sample.sql"
    path.write_text("DELETE FROM one;\nINSERT INTO two VALUES (1);")
    cursor = Mock()
    cursor.description = None
    cursor.rowcount = 1
    connection = Mock()
    connection.cursor.return_value = cursor
    connect = Mock(return_value=connection)
    monkeypatch.setattr(run_sql_file, "connect", connect)
    output: list[str] = []

    results = run_sql_file.run_sql_file(path, output=output.append)

    connect.assert_called_once_with("writer", select_database=False)
    assert [call.args[0] for call in cursor.execute.call_args_list] == [
        "DELETE FROM one",
        "INSERT INTO two VALUES (1)",
    ]
    assert [result.row_count for result in results] == [1, 1]
    assert output[-1].startswith("[2/2] INSERT INTO two")


def test_run_sql_file_stops_at_first_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "sample.sql"
    path.write_text("DELETE FROM one; DELETE FROM two; DELETE FROM three;")
    cursor = Mock()
    cursor.description = None
    cursor.rowcount = 1
    cursor.execute.side_effect = [None, RuntimeError("denied")]
    connection = Mock()
    connection.cursor.return_value = cursor
    monkeypatch.setattr(run_sql_file, "connect", Mock(return_value=connection))

    with pytest.raises(run_sql_file.SQLFileError, match="statement 2/3 failed"):
        run_sql_file.run_sql_file(path, output=lambda _: None)

    assert cursor.execute.call_count == 2
