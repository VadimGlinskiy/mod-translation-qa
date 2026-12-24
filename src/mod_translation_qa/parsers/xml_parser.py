from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from mod_translation_qa.core.exceptions import EetParseError, UnsafeXmlError

_DTD_OR_ENTITY = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


def reject_dtd_entities(text: str, *, base_offset: int = 0) -> None:
    match = _DTD_OR_ENTITY.search(text)
    if match:
        raise UnsafeXmlError(
            "EET XML must not contain DOCTYPE or ENTITY declarations",
            offset=base_offset + match.start(),
        )


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def parse_xml_block(
    block: str,
    *,
    ordinal: int | None = None,
    base_offset: int = 0,
    full_text: str | None = None,
) -> ET.Element:
    reject_dtd_entities(block, base_offset=base_offset)
    try:
        return ET.fromstring(block)
    except ET.ParseError as exc:
        line = None
        offset = base_offset
        position = getattr(exc, "position", None)
        if position:
            rel_line, rel_col = position
            line = rel_line
            if full_text is not None:
                prefix = full_text[:base_offset]
                line = line_of(full_text, base_offset) + rel_line - 1
                offset = sum(len(x) + 1 for x in prefix.splitlines()[: rel_line - 1]) + rel_col
        raise EetParseError(
            f"Malformed XML block: {exc}",
            offset=offset,
            line=line,
            ordinal=ordinal,
        ) from exc
