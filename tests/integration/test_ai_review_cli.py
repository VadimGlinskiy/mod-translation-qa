from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from typer.testing import CliRunner

from mod_translation_qa import cli
from mod_translation_qa.cli import app


def _write_candidate(path: Path, *, original: str = "Hello %Name%", translation: str = "Привет") -> None:
    path.write_text(
        "<DocumentElement>\n"
        "  <ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>ai_candidate</EDID><CHAMP>NAME</CHAMP>"
        f"<ORIGINAL>{original}</ORIGINAL><TRADUIT>{translation}</TRADUIT><INDEX>-1</INDEX>"
        "<STATUS>50</STATUS><COMMENTAIRE>NPC: Ada</COMMENTAIRE></ESP>\n"
        "</DocumentElement>\n",
        encoding="utf-8",
    )


class _RecordingProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        payload = json.loads(user_prompt)
        return json.dumps(
            {
                "record_id": payload["record"]["record_id"],
                "verdict": "suspect",
                "confidence": 0.6,
                "summary": "Проверьте плейсхолдер в исходном переводе.",
                "issues": [],
            }
        )


def _invoke(source: Path, database: Path, *, input_text: str = ""):
    return CliRunner().invoke(
        app,
        [
            "ai",
            "review",
            str(source),
            "--record-id",
            "INFO:0001:ai_candidate:NAME:-1",
            "--profile",
            "morrowind",
            "--db",
            str(database),
        ],
        input=input_text,
    )


def _last_json(output: str) -> dict:
    lines = output.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        candidate = "\n".join(lines[index:]).strip()
        if not candidate.startswith("{"):
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise AssertionError(f"No final JSON object in output: {output}")


def test_ai_review_requires_user_confirmation_and_caches_approved_answer(tmp_path, monkeypatch) -> None:
    source = tmp_path / "ai.xml"
    _write_candidate(source)
    database = tmp_path / "qa.sqlite"
    provider = _RecordingProvider()
    monkeypatch.setattr(cli, "configured_provider", lambda config: (provider, False))

    closed = _invoke(source, database)
    assert closed.exit_code == 0, closed.output
    assert _last_json(closed.output)["status"] == "cancelled"
    assert provider.calls == []

    declined = _invoke(source, database, input_text="n\n")

    assert declined.exit_code == 0, declined.output
    assert _last_json(declined.output)["status"] == "cancelled"
    assert provider.calls == []
    assert "Точное содержимое запроса" in declined.output
    assert "В теле запроса нет полного XML-файла" in declined.output
    assert "Ключ из QA_AI_API_KEY будет передан отдельно" in declined.output

    approved = _invoke(source, database, input_text="y\n")

    assert approved.exit_code == 0, approved.output
    approved_payload = _last_json(approved.output)
    assert approved_payload["status"] == "reviewed"
    assert approved_payload["applied"] is False
    assert provider.calls and "%Name%" in provider.calls[0][1]

    cached = _invoke(source, database)

    assert cached.exit_code == 0, cached.output
    assert _last_json(cached.output)["status"] == "cached"
    assert len(provider.calls) == 1
    connection = sqlite3.connect(database)
    try:
        cached_json = connection.execute("SELECT review_json FROM ai_review_cache").fetchone()[0]
    finally:
        connection.close()
    assert "Hello %Name%" not in cached_json
    assert "Привет" not in cached_json


def test_ai_review_does_not_call_provider_without_local_suspicion(tmp_path, monkeypatch) -> None:
    source = tmp_path / "ai.xml"
    _write_candidate(source, original="Open the gate.", translation="Открой ворота.")
    database = tmp_path / "qa.sqlite"
    provider = _RecordingProvider()
    monkeypatch.setattr(cli, "configured_provider", lambda config: (provider, False))

    result = CliRunner().invoke(
        app,
        [
            "ai",
            "review",
            str(source),
            "--record-id",
            "INFO:0001:ai_candidate:NAME:-1",
            "--profile",
            "morrowind",
            "--db",
            str(database),
        ],
        input="y\n",
    )

    assert result.exit_code == 2, result.output
    assert provider.calls == []
    assert "no suspicious findings" in result.output


def test_ai_review_is_disabled_without_explicit_configuration(tmp_path, monkeypatch) -> None:
    source = tmp_path / "ai.xml"
    _write_candidate(source)
    for name in (
        "QA_AI_ENABLED",
        "QA_AI_PROVIDER",
        "QA_AI_BASE_URL",
        "QA_AI_MODEL",
        "QA_AI_ALLOW_EXTERNAL",
        "QA_AI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    result = _invoke(source, tmp_path / "qa.sqlite", input_text="y\n")

    assert result.exit_code == 2
    assert "AI Reviewer is disabled" in result.output
