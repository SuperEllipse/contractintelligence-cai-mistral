"""Conservative read-only SQL validation for the MCP query tool."""

from __future__ import annotations

import re


class UnsafeQueryError(ValueError):
    """Raised when SQL is not a single, recognisably read-only statement."""


_ALLOWED_START = {"SELECT", "WITH", "SHOW", "DESCRIBE"}
_FORBIDDEN = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "CREATE",
    "ALTER",
    "TRUNCATE",
    "INVALIDATE",
    "REFRESH",
    "COMPUTE",
    "GRANT",
    "REVOKE",
    "SET",
    "UPSERT",
    "LOAD",
}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _strip_comments_and_mask_literals(sql: str) -> tuple[str, str]:
    """Return comment-free SQL and a copy with quoted content masked."""
    cleaned: list[str] = []
    masked: list[str] = []
    index = 0
    length = len(sql)

    while index < length:
        char = sql[index]
        following = sql[index + 1] if index + 1 < length else ""

        if char == "-" and following == "-":
            index += 2
            while index < length and sql[index] not in "\r\n":
                index += 1
            cleaned.append(" ")
            masked.append(" ")
            continue

        if char == "/" and following == "*":
            end = sql.find("*/", index + 2)
            if end < 0:
                raise UnsafeQueryError("unterminated block comment")
            cleaned.append(" ")
            masked.append(" ")
            index = end + 2
            continue

        if char in {"'", '"', "`"}:
            quote = char
            cleaned.append(char)
            masked.append(" ")
            index += 1
            while index < length:
                current = sql[index]
                cleaned.append(current)
                masked.append(" ")
                index += 1
                if current != quote:
                    continue
                if index < length and sql[index] == quote:
                    cleaned.append(sql[index])
                    masked.append(" ")
                    index += 1
                    continue
                break
            else:
                raise UnsafeQueryError("unterminated quoted value")
            continue

        cleaned.append(char)
        masked.append(char)
        index += 1

    return "".join(cleaned).strip(), "".join(masked).strip()


def validate_read_only(sql: str) -> str:
    """Validate and return one cleaned read-only Impala statement."""
    if not isinstance(sql, str) or not sql.strip():
        raise UnsafeQueryError("query must not be empty")

    cleaned, masked = _strip_comments_and_mask_literals(sql)
    if not cleaned:
        raise UnsafeQueryError("query must not be empty")

    semicolons = [match.start() for match in re.finditer(";", masked)]
    if semicolons:
        if len(semicolons) != 1 or masked[semicolons[0] + 1 :].strip():
            raise UnsafeQueryError("only one SQL statement is allowed")
        cleaned = cleaned[: semicolons[0]].rstrip()
        masked = masked[: semicolons[0]].rstrip()

    words = [match.group(0).upper() for match in _WORD.finditer(masked)]
    if not words or words[0] not in _ALLOWED_START:
        raise UnsafeQueryError(
            "query must start with SELECT, WITH, SHOW, or DESCRIBE"
        )
    forbidden = next((word for word in words if word in _FORBIDDEN), None)
    if forbidden:
        raise UnsafeQueryError(f"forbidden SQL keyword: {forbidden}")
    return cleaned
"""Read-only SQL guard implemented in step 2."""
