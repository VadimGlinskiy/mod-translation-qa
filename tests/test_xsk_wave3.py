from __future__ import annotations

import shutil
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from mod_translation_qa.analyzers.base import AnalyzerContext, RunStats
from mod_translation_qa.analyzers.semantic import SemanticAnalyzer, _RU_NUMBER_WORDS
from mod_translation_qa.analyzers.spelling import SpellingAnalyzer, _allowed
from mod_translation_qa.analyzers.terminology import _words_roughly_match
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import EetRecord, RecordIdentity, RecordKind
from mod_translation_qa.core.services import Services
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.profiles.loader import load_profile
from mod_translation_qa.services import ServiceError
from mod_translation_qa.worker.server import WorkerServer


def _make_record(original: str, translation: str, *, record_id: str = "1") -> EetRecord:
    return EetRecord(
        ordinal=0,
        identity=RecordIdentity(form_id=f"0000000{record_id}", edid="TEST_REC", grup="DIAL", champ="NAM1"),
        original=original,
        translation=translation,
        status=2,
        comment="",
        idstexte="",
        icon="",
        perso="",
        fields={},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
        kind=RecordKind.DIALOGUE,
    )


def _make_ctx(profile_id: str = "skyrim", *, hunspell_available: bool = False, lt_matches: list | None = None) -> AnalyzerContext:
    profile = load_profile(profile_id)
    dicts = DictionaryManager(profile)
    cfg = QaConfig(language_tool=lt_matches is not None)
    services = Services(cfg)
    services.hunspell = SimpleNamespace(available=hunspell_available, lookup=lambda _w: False, suggest=lambda _w, _n=3: [])
    if lt_matches is not None:
        services.language_tool = SimpleNamespace(check=lambda _t: lt_matches)
    return AnalyzerContext(
        profile=profile,
        dictionaries=dicts,
        morph=MorphEngine(dicts),
        services=services,
        config=cfg,
        stats=RunStats(),
    )


# --- XSK-20 ---
def test_xsk20_spelling_skips_partial_overlap_with_protected_range() -> None:
    # Span [4, 12) starts before protected <font> tag at [7, 13) and overlaps it.
    text = "абв гд <font> привет"
    match = SimpleNamespace(
        category="TYPOS",
        rule_id="MORFOLOGIK_RULE_RU_RU",
        offset=4,
        error_length=8,
        message="Ошибка",
        replacements=["исправление"],
    )
    ctx = _make_ctx(lt_matches=[match])
    rec = _make_record("abc def <font> hello", text)
    issues = list(SpellingAnalyzer().analyze(rec, ctx))
    assert issues == []


def test_xsk20_spelling_does_not_blindly_allow_hyphenated_word_without_hunspell() -> None:
    ctx = _make_ctx(hunspell_available=False)
    assert _allowed(ctx, "абвгдейка-xyzqwerty") is False


# --- XSK-21 ---
@pytest.mark.parametrize(
    ("num", "ru_word"),
    [
        ("15", "пятнадцать"),
        ("60", "шестьдесят"),
        ("200", "двести"),
    ],
)
def test_xsk21_semantic_ru_number_words(num: str, ru_word: str) -> None:
    assert _RU_NUMBER_WORDS.get(ru_word) == num
    ctx = _make_ctx()
    rec = _make_record(f"Bring me {num} apples.", f"Принеси мне {ru_word} яблок.")
    issues = list(SemanticAnalyzer().analyze(rec, ctx))
    assert not any(i.rule_id == "number_mismatch" for i in issues)


# --- XSK-25 ---
_FIXTURE_MINI = Path(__file__).parent / "fixtures" / "mini_mod.xml"


def test_xsk25_close_resources_resets_all_per_project_state() -> None:
    srv = WorkerServer(stdin=StringIO(), stdout=StringIO(), stderr=StringIO())
    srv.last_run_id = "run_old"
    srv.last_cache_key = "abc"
    srv.last_summary = {"total": 3}
    srv._baseline_translations = {"1": "sha"}
    srv._run_snapshots = {"run_old": {"total": 3}}
    srv._draft_revisions = {"1": 2}
    srv._xml_revision = 5
    srv._result_stale = True
    srv._dirty_record_ids = {"1"}

    srv._close_resources()

    assert srv.project is None
    assert srv.editor is None
    assert srv.last_result is None
    assert srv.last_run_id == ""
    assert srv.last_cache_key == ""
    assert srv.last_summary == {}
    assert srv._baseline_translations == {}
    assert srv._run_snapshots == {}
    assert srv._draft_revisions == {}
    assert srv._xml_revision == 0
    assert srv._result_stale is False
    assert srv._dirty_record_ids == set()


def test_xsk25_terms_variants_missing_bdd_raises_not_found(tmp_path: Path) -> None:
    xml_path = tmp_path / "mod.xml"
    shutil.copy2(_FIXTURE_MINI, xml_path)
    srv = WorkerServer(stdin=StringIO(), stdout=StringIO(), stderr=StringIO())
    srv._project_open({"xml_path": str(xml_path), "profile_id": "skyrim"})
    missing_bdd = tmp_path / "does_not_exist.sqlite"

    with pytest.raises(ServiceError) as exc_info:
        srv._terms_variants({"query": "Hello", "bdd_path": str(missing_bdd)})
    assert exc_info.value.code == "not_found"


# --- XSK-33 ---
def test_xsk33_words_roughly_match_rejects_unrelated_prefix_collisions() -> None:
    assert _words_roughly_match("камень", "камера") is False
    assert _words_roughly_match("камера", "камень") is False


def test_xsk33_words_roughly_match_keeps_valid_ru_inflections() -> None:
    assert _words_roughly_match("воронью", "воронья") is True
    assert _words_roughly_match("вороньей", "воронья") is True
    assert _words_roughly_match("скалу", "скала") is True
    assert _words_roughly_match("скалой", "скала") is True
