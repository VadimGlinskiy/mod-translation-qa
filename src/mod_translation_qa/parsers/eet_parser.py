from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Iterator

from mod_translation_qa.core.exceptions import EetParseError
from mod_translation_qa.core.models import EetRecord, RecordIdentity, sha256_bytes
from mod_translation_qa.parsers.base import DocumentInfo
from mod_translation_qa.parsers.xml_parser import line_of, parse_xml_block, reject_dtd_entities

ESP_BLOCK_RE = re.compile(r"[ \t]*<ESP(?:\s[^>]*)?>.*?</ESP>", re.DOTALL)
TRAD_TAG_RE = re.compile(r"<TRADUIT(?P<selfclosing>\s*/>|>(?P<body>.*?)</TRADUIT>)", re.DOTALL)
ROOT_OPEN_RE = re.compile(r"<DocumentElement(?:\s[^>]*)?>")
XML_ENCODING_RE = re.compile(rb"<\?xml[^>]*encoding=[\"']([^\"']+)[\"']", re.IGNORECASE)
UTF8_BOM = b"\xef\xbb\xbf"
DEFAULT_MAX_FILE_BYTES = 512 * 1024 * 1024
DEFAULT_MAX_FIELD_CHARS = 5_000_000

_REQUIRED_ID_FIELDS = ("GRUP", "ID", "EDID", "CHAMP", "INDEX")


class EetDocument:
    """A decoded EET XML document with exact source offsets for every record."""

    def __init__(
        self,
        *,
        path: Path,
        text: str,
        size_bytes: int,
        encoding: str,
        bom: bool,
        newline: str,
        newline_style: str,
        raw_sha256: str,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_field_chars: int = DEFAULT_MAX_FIELD_CHARS,
    ) -> None:
        self.path = path
        self.text = text
        self.size_bytes = size_bytes
        self.encoding = encoding
        self.bom = bom
        self.newline = newline
        self.newline_style = newline_style
        self.raw_sha256 = raw_sha256
        self.max_file_bytes = max_file_bytes
        self.max_field_chars = max_field_chars
        self.root_tag = "DocumentElement"
        self.expected_blocks = 0
        self._validate_envelope()

    def _validate_envelope(self) -> None:
        root = ROOT_OPEN_RE.search(self.text)
        if not root:
            raise EetParseError("Root element <DocumentElement> not found")
        first = ESP_BLOCK_RE.search(self.text)
        if not first:
            raise EetParseError("No <ESP> records found")
        if "<ESP" in self.text[: first.start()]:
            raise EetParseError("Unexpected <ESP> before the first complete record", offset=self.text.find("<ESP"))
        self.expected_blocks = sum(1 for _ in ESP_BLOCK_RE.finditer(self.text))
        last = None
        for last in ESP_BLOCK_RE.finditer(self.text):
            pass
        assert last is not None
        tail = self.text[last.end() :]
        if "<ESP" in tail:
            raise EetParseError(
                "Truncated or malformed <ESP> record near the end of the file",
                offset=last.end() + tail.find("<ESP"),
                line=line_of(self.text, last.end() + tail.find("<ESP")),
            )
        if "</DocumentElement>" not in tail:
            raise EetParseError("Missing closing </DocumentElement>; file may be truncated")

    def info(self, record_count: int | None = None) -> DocumentInfo:
        return DocumentInfo(
            path=str(self.path),
            size_bytes=self.size_bytes,
            encoding=self.encoding,
            bom=self.bom,
            newline=self.newline_style,
            record_count=self.expected_blocks if record_count is None else record_count,
            root_tag=self.root_tag,
        )

    def iter_records(self) -> Iterator[EetRecord]:
        occurrences: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
        for ordinal, match in enumerate(ESP_BLOCK_RE.finditer(self.text)):
            block = match.group(0)
            base = match.start()
            elem = parse_xml_block(
                block,
                ordinal=ordinal,
                base_offset=base,
                full_text=self.text,
            )
            if elem.tag != "ESP":
                raise EetParseError(f"Expected <ESP>, got <{elem.tag}>", ordinal=ordinal, offset=base)
            fields: dict[str, str] = {}
            for child in elem:
                if child.tag in fields:
                    raise EetParseError(
                        f"Duplicate field <{child.tag}> in record",
                        ordinal=ordinal,
                        offset=base,
                        line=line_of(self.text, base),
                    )
                if len(child):
                    raise EetParseError(
                        f"Field <{child.tag}> contains nested XML elements; EET fields must be text",
                        ordinal=ordinal,
                        offset=base,
                        line=line_of(self.text, base),
                    )
                value = child.text or ""
                if len(value) > self.max_field_chars:
                    raise EetParseError(
                        f"Field <{child.tag}> is too long: {len(value)} chars > {self.max_field_chars}",
                        ordinal=ordinal,
                        offset=base,
                        line=line_of(self.text, base),
                    )
                fields[child.tag] = value
            grup = fields.get("GRUP", "")
            form_id = fields.get("ID", "")
            edid = fields.get("EDID", "")
            champ = fields.get("CHAMP", "")
            index = fields.get("INDEX", "")
            missing = tuple(
                name
                for name in _REQUIRED_ID_FIELDS
                if not {"GRUP": grup, "ID": form_id, "EDID": edid, "CHAMP": champ, "INDEX": index}[name]
            )
            identity = RecordIdentity(
                grup=grup,
                form_id=form_id,
                edid=edid,
                champ=champ,
                index=index,
                missing=missing,
            )
            base_key = identity.base_key()
            occurrences[base_key] += 1
            identity.occurrence = occurrences[base_key]

            trad = TRAD_TAG_RE.search(block)
            if trad is None:
                trad_tag_start = trad_tag_end = -1
                content_start = content_end = None
                self_closing = True
            else:
                trad_tag_start = base + trad.start()
                trad_tag_end = base + trad.end()
                if trad.group("selfclosing").endswith("/>"):
                    content_start = content_end = None
                    self_closing = True
                else:
                    content_start = base + trad.start("body")
                    content_end = base + trad.end("body")
                    self_closing = False

            yield EetRecord(
                ordinal=ordinal,
                identity=identity,
                original=fields.get("ORIGINAL", ""),
                translation=fields.get("TRADUIT", ""),
                status=fields.get("STATUS", ""),
                comment=fields.get("COMMENTAIRE", ""),
                idstexte=fields.get("IDSTEXTE", ""),
                icon=fields.get("ICON", ""),
                perso=fields.get("PERSO", ""),
                fields=fields,
                block_start=base,
                block_end=match.end(),
                trad_tag_start=trad_tag_start,
                trad_tag_end=trad_tag_end,
                trad_content_start=content_start,
                trad_content_end=content_end,
                trad_self_closing=self_closing,
            )


class EetParser:
    def __init__(self, *, max_file_bytes: int = 512 * 1024 * 1024, max_field_chars: int = 5_000_000) -> None:
        self.max_file_bytes = max_file_bytes
        self.max_field_chars = max_field_chars

    def open(self, path: str | Path) -> EetDocument:
        p = Path(path)
        size_bytes = p.stat().st_size
        if size_bytes > self.max_file_bytes:
            raise EetParseError(
                f"File is too large: {size_bytes} bytes > limit {self.max_file_bytes}",
                offset=0,
            )
        with p.open("rb") as stream:
            raw = stream.read(min(size_bytes + 1, self.max_file_bytes + 1))
        if len(raw) > self.max_file_bytes:
            raise EetParseError(
                f"File is too large: at least {len(raw)} bytes > limit {self.max_file_bytes}",
                offset=0,
            )
        if len(raw) != size_bytes:
            raise EetParseError("File changed while it was being read", offset=0)
        encoding, bom, text = self._decode(p, raw)
        reject_dtd_entities(text)
        crlf = raw.count(b"\r\n")
        lf_only = raw.count(b"\n") - crlf
        if crlf and lf_only:
            newline, style = "\r\n", "mixed"
        elif crlf:
            newline, style = "\r\n", "CRLF"
        else:
            newline, style = "\n", "LF"
        return EetDocument(
            path=p,
            text=text,
            size_bytes=len(raw),
            encoding=encoding,
            bom=bom,
            newline=newline,
            newline_style=style,
            raw_sha256=sha256_bytes(raw),
            max_file_bytes=self.max_file_bytes,
            max_field_chars=self.max_field_chars,
        )

    def iter_records(self, path: str | Path) -> Iterator[EetRecord]:
        yield from self.open(path).iter_records()

    def _decode(self, path: Path, raw: bytes) -> tuple[str, bool, str]:
        declared = "utf-8"
        match = XML_ENCODING_RE.search(raw[:300])
        if match:
            declared = match.group(1).decode("ascii", errors="replace")
        normalized = declared.lower().replace("_", "-")
        bom = raw.startswith(UTF8_BOM)
        if normalized in {"utf-8", "utf8"}:
            codec = "utf-8-sig" if bom else "utf-8"
            encoding = "utf-8"
        else:
            if bom:
                raise EetParseError(f"UTF-8 BOM conflicts with declared encoding {declared!r}")
            codec = {"windows-1251": "cp1251", "cp1251": "cp1251"}.get(normalized, declared)
            encoding = codec
        try:
            return encoding, bom, raw.decode(codec)
        except UnicodeDecodeError as exc:
            raise EetParseError(
                f"Cannot decode {path.name} as {codec}: {exc.reason}",
                offset=exc.start,
                line=raw[: exc.start].count(b"\n") + 1,
            ) from exc
