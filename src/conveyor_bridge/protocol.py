from __future__ import annotations

from dataclasses import dataclass


class ProtocolError(ValueError):
    """Raised when an Arduino protocol line is malformed."""


@dataclass(frozen=True)
class ParsedLine:
    kind: str
    fields: tuple[str, ...]
    raw: str


def parse_line(line: str) -> ParsedLine:
    raw = line.strip("\r\n \t")
    if not raw:
        raise ProtocolError("empty line")
    parts = tuple(part.strip() for part in raw.split(","))
    kind = parts[0]
    if kind not in {"ACK", "ERROR", "EVENT", "STATE", "STATUS"}:
        raise ProtocolError(f"unknown message kind: {kind}")
    if kind in {"ACK", "ERROR"} and len(parts) < 3:
        raise ProtocolError(f"{kind} requires sequence and result")
    if kind == "EVENT" and len(parts) < 3:
        raise ProtocolError("EVENT requires name and value")
    if kind == "STATE" and len(parts) != 2:
        raise ProtocolError("STATE requires exactly one value")
    if kind == "STATUS" and len(parts) < 5:
        raise ProtocolError("STATUS requires sequence, state, PWM and board ID")
    return ParsedLine(kind=kind, fields=parts[1:], raw=raw)


def format_command(command: str, sequence: int, *arguments: object) -> str:
    tokens = [command, str(sequence), *(str(argument) for argument in arguments)]
    for token in tokens:
        if not token or any(character in token for character in ",\r\n"):
            raise ProtocolError(f"invalid command token: {token!r}")
    return ",".join(tokens) + "\n"
