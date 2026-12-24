class QaError(Exception):
    """Base error for the QA engine."""


class ConfigurationError(QaError):
    """Invalid profile or engine configuration."""


class ProfileNotFoundError(ConfigurationError):
    """Requested game profile does not exist."""


class DictionaryError(QaError):
    """Dictionary or paradigm data is invalid."""


class EetParseError(QaError):
    def __init__(self, message: str, *, offset: int | None = None, line: int | None = None, ordinal: int | None = None):
        self.offset = offset
        self.line = line
        self.ordinal = ordinal
        where = []
        if ordinal is not None:
            where.append(f"record #{ordinal + 1}")
        if line is not None:
            where.append(f"line {line}")
        if offset is not None:
            where.append(f"offset {offset}")
        suffix = f" ({', '.join(where)})" if where else ""
        super().__init__(message + suffix)


class UnsafeXmlError(EetParseError):
    """XML contains DTD or entity declarations."""


class EetWriteError(QaError):
    """Safe write failed; original file must remain untouched."""


class FixConflictError(QaError):
    """Two fixes target the same fragment or contradict each other."""


class AnalyzerError(QaError):
    """Analyzer failed; the rest of the run continues."""
