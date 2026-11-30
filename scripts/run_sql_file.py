"""Execute a committed sql/*.sql file as the Impala writer user."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.impala import connect  # noqa: E402
from common.sql import split_sql_statements  # noqa: E402

SQL_DIR = ROOT / "sql"


@dataclass(frozen=True)
class StatementResult:
    """Execution summary for one SQL statement."""

    first_line: str
    row_count: int


class SQLFileError(RuntimeError):
    """A SQL file could not be parsed or fully executed."""


def _first_line(statement: str) -> str:
    return next(line.strip() for line in statement.splitlines() if line.strip())


def run_sql_file(
    path: Path, *, output: Callable[[str], None] = print
) -> list[StatementResult]:
    """Run all statements in a SQL file, stopping at the first failure."""
    try:
        statements = split_sql_statements(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SQLFileError(f"cannot read or parse {path}: {exc}") from exc
    if not statements:
        raise SQLFileError(f"{path} contains no SQL statements")

    results: list[StatementResult] = []
    try:
        connection = connect("writer", select_database=False)
    except Exception as exc:
        raise SQLFileError(f"could not connect to Impala as writer: {exc}") from exc
    try:
        try:
            cursor = connection.cursor()
        except Exception as exc:
            raise SQLFileError(f"could not open an Impala writer cursor: {exc}") from exc
        try:
            for number, statement in enumerate(statements, start=1):
                first_line = _first_line(statement)
                try:
                    cursor.execute(statement)
                    if cursor.description:
                        row_count = len(cursor.fetchall())
                    else:
                        row_count = (
                            -1 if cursor.rowcount is None else int(cursor.rowcount)
                        )
                except Exception as exc:
                    raise SQLFileError(
                        f"{path}: statement {number}/{len(statements)} failed "
                        f"({first_line}): {exc}"
                    ) from exc
                results.append(StatementResult(first_line, row_count))
                output(
                    f"[{number}/{len(statements)}] {first_line} "
                    f"(row_count={row_count})"
                )
        finally:
            cursor.close()
    finally:
        connection.close()
    return results


def _sql_path(value: str) -> Path:
    path = (ROOT / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
    if path.suffix.lower() != ".sql" or not path.is_relative_to(SQL_DIR.resolve()):
        raise argparse.ArgumentTypeError("FILE must be a .sql file under sql/")
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"SQL file does not exist: {value}")
    return path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=_sql_path, help="path under sql/")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        run_sql_file(args.file)
    except SQLFileError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
