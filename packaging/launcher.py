from __future__ import annotations

import os
import sys
from pathlib import Path


def _configure_portable_runtime() -> None:
    if not getattr(sys, "frozen", False):
        return

    bundle_root = Path(sys.executable).resolve().parent
    java_home = bundle_root / "runtime" / "java"
    java_bin = java_home / "bin"
    language_tool_root = bundle_root / "runtime" / "languagetool"
    hunspell_aff = bundle_root / "data" / "dictionaries" / "ru_RU.aff"

    if java_bin.is_dir():
        os.environ["JAVA_HOME"] = str(java_home)
        os.environ["PATH"] = str(java_bin) + os.pathsep + os.environ.get("PATH", "")
    if language_tool_root.is_dir():
        os.environ["LTP_PATH"] = str(language_tool_root)
    if hunspell_aff.is_file():
        os.environ.setdefault("QA_HUNSPELL_DICT", str(hunspell_aff))


def main() -> None:
    _configure_portable_runtime()
    from mod_translation_qa.cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
