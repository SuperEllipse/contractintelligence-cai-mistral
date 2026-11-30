"""SQL text helpers shared by loaders and command-line scripts."""

from __future__ import annotations


def split_sql_statements(text: str) -> list[str]:
    """Split SQL on semicolons outside quoted text and comments."""
    statements: list[str] = []
    current: list[str] = []
    quote: str | None = None
    index = 0

    while index < len(text):
        character = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""

        if quote is not None:
            current.append(character)
            if character == "\\" and following:
                current.append(following)
                index += 2
                continue
            if character == quote:
                if following == quote:
                    current.append(following)
                    index += 2
                    continue
                quote = None
            index += 1
            continue

        if character == "-" and following == "-":
            newline = text.find("\n", index + 2)
            if newline < 0:
                current.append(" ")
                index = len(text)
            else:
                current.append("\n")
                index = newline + 1
            continue

        if character == "/" and following == "*":
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("unterminated SQL block comment")
            comment = text[index + 2 : end]
            current.append("\n" * comment.count("\n") or " ")
            index = end + 2
            continue

        if character in {"'", '"', "`"}:
            quote = character
            current.append(character)
        elif character == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
        else:
            current.append(character)
        index += 1

    if quote is not None:
        raise ValueError(f"unterminated SQL {quote} quoted text")

    trailing = "".join(current).strip()
    if trailing:
        statements.append(trailing)
    return statements
