from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from mod_translation_qa.core.exceptions import EetParseError, UnsafeXmlError

_DTD_OR_ENTITY = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_NUMERIC_CHAR_REF = re.compile(r"&#(?:x[0-9a-fA-F]+|[0-9]+);")
_PROTECTED_XML = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>", re.DOTALL)
_EET_REF_PREFIX = "[[EETREF_"


def reject_dtd_entities(text: str, *, base_offset: int = 0) -> None:
    match = _DTD_OR_ENTITY.search(text)
    if match:
        raise UnsafeXmlError(
            "EET XML must not contain DOCTYPE or ENTITY declarations",
            offset=base_offset + match.start(),
        )


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _is_xml10_char_ref(match: re.Match[str]) -> bool:
    value = match.group()[2:-1]
    try:
        codepoint = int(value[1:], 16) if value.startswith(("x", "X")) else int(value)
    except ValueError:
        return False
    return codepoint in (0x9, 0xA, 0xD) or 0x20 <= codepoint <= 0xD7FF or 0xE000 <= codepoint <= 0xFFFD or 0x10000 <= codepoint <= 0x10FFFF


def _replace_invalid_char_refs(block: str, replacement) -> str:
    parts: list[str] = []
    position = 0
    for protected in _PROTECTED_XML.finditer(block):
        segment = block[position : protected.start()]
        parts.append(
            _NUMERIC_CHAR_REF.sub(
                lambda match: replacement(match) if not _is_xml10_char_ref(match) else match.group(),
                segment,
            )
        )
        parts.append(protected.group())
        position = protected.end()
    parts.append(
        _NUMERIC_CHAR_REF.sub(
            lambda match: replacement(match) if not _is_xml10_char_ref(match) else match.group(),
            block[position:],
        )
    )
    return "".join(parts)


def _element_contains_reserved_eet_ref(element: ET.Element) -> bool:
    return any(
        _EET_REF_PREFIX in value
        for node in element.iter()
        for value in (node.text, node.tail, *node.attrib.values())
        if value is not None
    )


def _base36(value: int) -> str:
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if value == 0:
        return "0"
    digits = []
    while value:
        value, remainder = divmod(value, 36)
        digits.append(alphabet[remainder])
    return "".join(reversed(digits))


def _parse_block_preserving_invalid_refs(block: str) -> ET.Element:
    invalid_refs = [match.group() for match in _NUMERIC_CHAR_REF.finditer(block) if not _is_xml10_char_ref(match)]
    if not invalid_refs:
        raise ValueError("block has no invalid XML 1.0 numeric character references")

    baseline = _replace_invalid_char_refs(block, lambda match: "&amp;" + match.group()[1:])
    baseline_element = ET.fromstring(baseline)
    if _element_contains_reserved_eet_ref(baseline_element):
        raise EetParseError("Input contains reserved EET reference marker")

    tokens: dict[str, str] = {}
    counter = 0

    def make_token(match: re.Match[str]) -> str:
        nonlocal counter
        reference = match.group()
        while True:
            suffix = _base36(counter)
            counter += 1
            token = "Q" + suffix.rjust(len(reference) - 1, "0")
            if len(token) != len(reference):
                raise EetParseError("Too many invalid EET character references in one record")
            if token not in block and token not in tokens:
                tokens[token] = f"[[EETREF_{reference.encode('ascii').hex()}]]"
                return token

    safe_block = _replace_invalid_char_refs(block, make_token)
    element = ET.fromstring(safe_block)

    def restore(value: str | None) -> str | None:
        if value is None:
            return None
        for token, marker in tokens.items():
            value = value.replace(token, marker)
        return value

    for node in element.iter():
        node.text = restore(node.text)
        node.tail = restore(node.tail)
        for name, value in list(node.attrib.items()):
            node.set(name, restore(value) or "")
    return element


def parse_xml_block(
    block: str,
    *,
    ordinal: int | None = None,
    base_offset: int = 0,
    full_text: str | None = None,
) -> ET.Element:
    reject_dtd_entities(block, base_offset=base_offset)
    try:
        element = ET.fromstring(block)
        if _element_contains_reserved_eet_ref(element):
            raise EetParseError("Input contains reserved EET reference marker", offset=base_offset)
        return element
    except ET.ParseError as exc:
        invalid_refs = [match for match in _NUMERIC_CHAR_REF.finditer(block) if not _is_xml10_char_ref(match)]
        if invalid_refs:
            try:
                return _parse_block_preserving_invalid_refs(block)
            except EetParseError:
                raise
            except ET.ParseError:
                pass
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
