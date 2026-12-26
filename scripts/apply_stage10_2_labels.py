from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

LABELING_DIR = Path(__file__).resolve().parent.parent / "qa_workspace" / "stage10_protocol" / "labeling_10_2"

# Exact English user-facing strings in OrdenDesDrachen_fresh that were genuinely left untranslated
ORDEN_CONFIRMED_UNTRANSLATED_TEXTS = {
    "Novice",
    "Adept",
    "Son",
    "Daughter",
    "Father",
    "Mother",
    "Sack",
    "Countess",
    "Hit!",
    "Training",
    "Yes.",
    "No.",
    "Bread",
    "What are you doing here?",
    "I don't think so.",
    "I'm not sure.",
    "Order",
    "I don't know.",
    "Undead.",
}

# Mixed English + fictional gibberish lines in OrdenDesDrachen_fresh -> mark unclear without 2nd reviewer
ORDEN_AMBIGUOUS_COPIED_ORDINALS = {11976, 11977, 17068}

# Saturalia semantic cases that are nuanced/long or questionable without 2nd human reviewer -> "неясно"
SATURALIA_DISPUTED_SEMANTIC_UIDS = {
    "BOOK|01001157|TRKSNLHNewLifeBook|DESC|1",
    "INFO|01001880|GREETING|NAM1|1",
    "INFO|01001888|TRKSNLHTopicA|NAM1|1",
    "INFO|010018B3|TRKSNLHTopicE|NAM1|1",
    "INFO|010026CA|TRKSNLHCheerQuestTopicRecruitB|NAM1|1",
    "QUST|0100111B|TRKSNLHFoundationQuest|CNAM|6",
    "QUST|0100111B|TRKSNLHFoundationQuest|CNAM|9",
    "QUST|01001FBE|TRKSNLHCheerQuest|CNAM|13",
    "QUST|01001FBE|TRKSNLHCheerQuest|CNAM|14",
}


def label_shroud_issue(row: dict) -> dict:
    rule = row["rule_id"]
    if rule == "placeholder_mismatch" and str(row.get("original_fragment") or "").startswith("Demonic"):
        row["label"] = "корректный перевод"
        row["rationale"] = "Название пресета глаз с цифрой (Demonic2/3/4 -> Демонические2/3/4), не является форматным плейсхолдером."
        row["source"] = "оригинал XML и спецификация полей EYES.FULL Oblivion"
        row["reviewer_provenance"] = "objective_structural_check"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row
    raise ValueError(f"Unhandled shroud issue: {row['record_uid']} {rule}")


def label_orden_issue(row: dict) -> dict:
    rule = row["rule_id"]
    uid = row["record_uid"]
    ordinal = row["record_ordinal"]
    orig = (row.get("original") or "").strip()
    frag = (row.get("original_fragment") or "").strip()

    if rule == "placeholder_mismatch":
        if ordinal == 2915:
            row["label"] = "ошибка подтверждена"
            row["rationale"] = "Смещение строки SCDA: оригиналу 'Abort' подставлена чужая реплика с форматной меткой '%.0f'."
            row["source"] = "пара ORIGINAL/TRADUIT в снимке XML"
            row["reviewer_provenance"] = "objective_structural_check"
        elif frag == "Gold001":
            row["label"] = "корректный перевод"
            row["rationale"] = "Идентификатор предмета в скрипте Oblivion нечувствителен к регистру (Gold001 == gold001)."
            row["source"] = "правила скриптового движка Oblivion"
            row["reviewer_provenance"] = "objective_structural_check"
        else:
            raise ValueError(f"Unhandled orden placeholder_mismatch: {uid} {ordinal}")
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "book_dropcap_mismatch":
        row["label"] = "ошибка подтверждена"
        row["rationale"] = "В русской книге оставлена английская текстура буквицы Book/fancy_font/*.dds вместо русской Book_rus/fancy_font/r_*.dds."
        row["source"] = "канон локализации книг Oblivion 1С"
        row["reviewer_provenance"] = "objective_structural_check"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "tag_mismatch":
        if ordinal == 6693:
            row["label"] = "ошибка подтверждена"
            row["rationale"] = "Нелокализованные английские буквицы в ODDBuchPROPHEZEIUNG (общий дефект с book_dropcap_mismatch)."
            row["source"] = "канон локализации книг Oblivion 1С"
            row["reviewer_provenance"] = "objective_structural_check"
        else:
            row["label"] = "корректный перевод"
            row["rationale"] = "Допустимая замена английской буквицы на русскую Book_rus/fancy_font/r_*.dds и каноническая вёрстка <BR> книги из 1С."
            row["source"] = "канон локализации книг Oblivion 1С"
            row["reviewer_provenance"] = "objective_structural_check"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "line_break_mismatch":
        if uid.startswith("BOOK|"):
            row["label"] = "корректный перевод"
            row["rationale"] = "В книгах Oblivion (BOOK.DESC) переносы строк задаются тегом <br>, а сырые символы \\n движком игнорируются."
            row["source"] = "правила рендеринга книг Oblivion"
            row["reviewer_provenance"] = "objective_structural_check"
        else:
            row["label"] = "корректный перевод"
            row["rationale"] = "Завершающий перенос строки \\n в скрипте SCTX не меняет исполняемый код Oblivion."
            row["source"] = "правила скриптового движка Oblivion"
            row["reviewer_provenance"] = "objective_structural_check"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "space_before_punctuation":
        row["label"] = "ошибка подтверждена"
        row["rationale"] = "Лишний пробел перед вопросительным знаком в русском тексте книги."
        row["source"] = "правила русской пунктуации и типографики"
        row["reviewer_provenance"] = "objective_structural_check"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "untranslated_fragment":
        if frag == "P.S":
            row["label"] = "корректный перевод"
            row["rationale"] = "Международное эпистолярное сокращение P.S. допустимо сохранять в русском переводе писем."
            row["source"] = "правила русской типографики и стиль писем 1С"
            row["reviewer_provenance"] = "objective_structural_check"
            row["disputed"] = False
        elif ordinal == 6985:
            row["label"] = "корректный перевод"
            row["rationale"] = "Таблица даэдрического алфавита (ODDKatharDaedricBook), где латинские буквы отображаются шрифтом Daedric face=4."
            row["source"] = "оригинал XML и механика шрифтов Oblivion"
            row["reviewer_provenance"] = "objective_structural_check"
            row["disputed"] = False
        elif ordinal == 6742:
            row["label"] = "неясно"
            row["rationale"] = "Фрагмент 'supplex intale of man' содержит псевдолатынь и английские слова 'of man'; без второго проверяющего статус оставлен неясным."
            row["source"] = "оригинал XML (требуется второй проверяющий)"
            row["reviewer_provenance"] = "ai_single_reviewer_draft"
            row["disputed"] = True
        else:
            row["label"] = "корректный перевод"
            row["rationale"] = "Вымышленный внутриигровой язык/приветствие/заклинание мода (E Mephala de alan, наречие Серая/некромантов), не подлежит переводу."
            row["source"] = "оригинал XML и контекст мода Orden des Drachen"
            row["reviewer_provenance"] = "ai_single_reviewer_draft"
            row["disputed"] = False
        row["second_reviewer"] = None
        return row

    if rule == "copied_original":
        if orig in ORDEN_CONFIRMED_UNTRANSLATED_TEXTS:
            row["label"] = "ошибка подтверждена"
            row["rationale"] = f"Пользовательская строка '{orig}' осталась непереведённой на английском языке."
            row["source"] = "пара ORIGINAL/TRADUIT в снимке XML"
            row["reviewer_provenance"] = "objective_structural_check"
            row["disputed"] = False
        elif orig in {"Script Effect", "Dummy Cell", "Dummy"} or orig.startswith("ODD"):
            row["label"] = "корректный перевод"
            row["rationale"] = "Служебное имя эффекта/ячейки-заглушки или внутренний идентификатор топика (EDID), не требующий перевода."
            row["source"] = "спецификация служебных записей Oblivion"
            row["reviewer_provenance"] = "objective_structural_check"
            row["disputed"] = False
        elif ordinal in {6979, 6981}:
            row["label"] = "корректный перевод"
            row["rationale"] = "Игровой шифр замены и ключ к нему (ODDNoteAss24Rezept); перевод сломал бы головоломку."
            row["source"] = "оригинал XML (игровой шифр)"
            row["reviewer_provenance"] = "objective_structural_check"
            row["disputed"] = False
        elif ordinal in ORDEN_AMBIGUOUS_COPIED_ORDINALS:
            row["label"] = "неясно"
            row["rationale"] = "Смешанная реплика из вымышленного наречия и английского слова 'rumors'; без второго проверяющего оставлена неясной."
            row["source"] = "оригинал XML (требуется второй проверяющий)"
            row["reviewer_provenance"] = "ai_single_reviewer_draft"
            row["disputed"] = True
        else:
            row["label"] = "корректный перевод"
            row["rationale"] = "Реплика на вымышленном внутриигровом языке/боевой клич/заклинание, намеренно не переведённое в оригинале."
            row["source"] = "оригинал XML и контекст мода Orden des Drachen"
            row["reviewer_provenance"] = "ai_single_reviewer_draft"
            row["disputed"] = False
        row["second_reviewer"] = None
        return row

    raise ValueError(f"Unhandled orden rule: {rule} ({uid})")


def label_saturalia_issue(row: dict) -> dict:
    rule = row["rule_id"]
    uid = row["record_uid"]
    orig = (row.get("original") or "").strip()

    if rule == "copied_original" and orig == "Script Effect":
        row["label"] = "корректный перевод"
        row["rationale"] = "Служебное имя скриптового эффекта Oblivion (Script Effect)."
        row["source"] = "спецификация служебных записей Oblivion"
        row["reviewer_provenance"] = "objective_structural_check"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "lt_spelling":
        row["label"] = "корректный перевод"
        row["rationale"] = f"Ложное срабатывание орфографии LanguageTool на корректном русском слове или лор-термине TES ('{row.get('original_fragment')}')."
        row["source"] = "канон терминологии TES 1С и нормы русского языка"
        row["reviewer_provenance"] = "ai_single_reviewer_draft"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule == "lt_opredelenia":
        row["label"] = "рекомендация"
        row["rationale"] = "Стилистическое замечание о двух придаточных 'которым... и который...'; грамматической ошибкой не является."
        row["source"] = "стилистика русского языка"
        row["reviewer_provenance"] = "ai_single_reviewer_draft"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if rule in {"lt_vvodnoe_slovo", "lt_uppercase_sentence_start", "lt_doublene"}:
        row["label"] = "корректный перевод"
        row["rationale"] = "Ложное срабатывание грамматического правила LanguageTool (устойчивое восклицание 'Ах ты', продолжение цитат после многоточия, либо смысловое 'не неудачник')."
        row["source"] = "нормы русской грамматики и оригинал XML"
        row["reviewer_provenance"] = "ai_single_reviewer_draft"
        row["second_reviewer"] = None
        row["disputed"] = False
        return row

    if row["analyzer"] == "semantic":
        if uid in SATURALIA_DISPUTED_SEMANTIC_UIDS:
            row["label"] = "неясно"
            row["rationale"] = "Спорный смысловой случай (длинная запись, перестройка времени/структуры или дубль в оригинале); без второго проверяющего оставлен неясным по протоколу 10.2."
            row["source"] = "оригинал XML (требуется второй проверяющий)"
            row["reviewer_provenance"] = "ai_single_reviewer_draft"
            row["second_reviewer"] = None
            row["disputed"] = True
        else:
            row["label"] = "корректный перевод"
            row["rationale"] = "Идиоматическая передача отрицания или объединение коротких предложений без потери смысла (черновая оценка ИИ, не эталон человека)."
            row["source"] = "пара ORIGINAL/TRADUIT в снимке XML"
            row["reviewer_provenance"] = "ai_single_reviewer_draft"
            row["second_reviewer"] = None
            row["disputed"] = False
        return row

    raise ValueError(f"Unhandled saturalia rule: {rule} ({uid})")


def label_thundercat_issue(row: dict) -> dict:
    rule = row["rule_id"]
    if rule == "copied_original":
        row["label"] = "корректный перевод"
        row["rationale"] = "Служебная ячейка-заглушка (Dummy cell), не отображаемая игроку."
        row["source"] = "спецификация служебных записей Oblivion"
        row["reviewer_provenance"] = "objective_structural_check"
    elif rule == "lt_many_pnn":
        row["label"] = "корректный перевод"
        row["rationale"] = "Стилистическая имитация сбивчивой речи соответствует оригиналу ('I...I don't...know...')."
        row["source"] = "пара ORIGINAL/TRADUIT в снимке XML"
        row["reviewer_provenance"] = "ai_single_reviewer_draft"
    elif rule == "possible_omission":
        row["label"] = "корректный перевод"
        row["rationale"] = "Три коротких предложения оригинала естественно объединены в два без потери смысла."
        row["source"] = "пара ORIGINAL/TRADUIT в снимке XML"
        row["reviewer_provenance"] = "ai_single_reviewer_draft"
    else:
        raise ValueError(f"Unhandled thundercat rule: {rule}")
    row["second_reviewer"] = None
    row["disputed"] = False
    return row


def main() -> int:
    handlers = {
        "shroud": label_shroud_issue,
        "orden": label_orden_issue,
        "saturalia": label_saturalia_issue,
        "thundercat": label_thundercat_issue,
    }
    for corpus, fn in handlers.items():
        src = LABELING_DIR / f"{corpus}_issues_10_2.jsonl"
        dst = LABELING_DIR / f"{corpus}_issues_labeled.jsonl"
        rows = [json.loads(line) for line in src.read_text(encoding="utf-8").splitlines() if line.strip()]
        labeled = [fn(r) for r in rows]
        with dst.open("w", encoding="utf-8") as fh:
            for r in labeled:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        counts = Counter((r["rule_id"], r["label"], r["reviewer_provenance"]) for r in labeled)
        print(f"=== {corpus}: {len(labeled)} labeled -> {dst.name} ===")
        for (rule, lbl, prov), cnt in sorted(counts.items()):
            print(f"  {rule:26s} | {lbl:20s} | {prov:26s} | {cnt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
