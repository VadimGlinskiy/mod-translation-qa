from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.analyzers.base import AnalyzerContext, RunStats
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import EetRecord, RecordIdentity
from mod_translation_qa.core.services import Services
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.profiles.loader import load_profile

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def profile():
    return load_profile("morrowind")


@pytest.fixture(scope="session")
def dictionaries(profile):
    return DictionaryManager(profile)


@pytest.fixture(scope="session")
def morph(dictionaries):
    return MorphEngine(dictionaries)


@pytest.fixture(autouse=True)
def _isolate_localappdata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent tests from writing SQLite projects, drafts, or history into real %LOCALAPPDATA% (AUD2-03)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))


@pytest.fixture
def config(tmp_path):
    return QaConfig(
        language_tool=False,
        progress_every=0,
        backup_dir=tmp_path / "backups",
        journal_dir=tmp_path / "journal",
    )


@pytest.fixture
def context(profile, dictionaries, morph, config):
    return AnalyzerContext(
        profile=profile,
        dictionaries=dictionaries,
        morph=morph,
        services=Services(config),
        config=config,
        stats=RunStats(),
    )


@pytest.fixture
def mini_xml() -> str:
    return (FIXTURES / "mini_mod.xml").read_text(encoding="utf-8")


@pytest.fixture
def mini_eet(tmp_path: Path, mini_xml: str) -> Path:
    path = tmp_path / "mini_mod.xml"
    path.write_bytes(("\ufeff" + mini_xml.replace("\n", "\r\n")).encode("utf-8"))
    return path


@pytest.fixture
def mini_records(mini_eet):
    return list(EetParser().open(mini_eet).iter_records())


@pytest.fixture
def make_record():
    def factory(
        original: str,
        translation: str,
        *,
        grup: str = "INFO",
        champ: str = "NAME",
        edid: str = "test",
        form_id: str = "1",
        index: str = "-1",
        status: str = "50",
        comment: str = "",
        ordinal: int = 0,
    ) -> EetRecord:
        fields = {
            "GRUP": grup,
            "ID": form_id,
            "EDID": edid,
            "CHAMP": champ,
            "ORIGINAL": original,
            "TRADUIT": translation,
            "PERSO": "",
            "INDEX": index,
            "STATUS": status,
            "IDSTEXTE": "-1",
            "COMMENTAIRE": comment,
            "ICON": "-1",
        }
        return EetRecord(
            ordinal=ordinal,
            identity=RecordIdentity(
                grup=grup,
                form_id=form_id,
                edid=edid,
                champ=champ,
                index=index,
            ),
            original=original,
            translation=translation,
            status=status,
            comment=comment,
            idstexte="-1",
            icon="-1",
            perso="",
            fields=fields,
            block_start=0,
            block_end=0,
            trad_tag_start=0,
            trad_tag_end=0,
            trad_content_start=0,
            trad_content_end=len(translation) if translation else None,
            trad_self_closing=not translation,
        )

    return factory
