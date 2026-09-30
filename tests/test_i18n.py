import string
from datetime import date

import pytest

from paycheck.advocate import load_ladder
from paycheck.i18n import CATALOG, TRANSLATED, day, display_name, for_speech, script_language, tr


def fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


# --- The table itself ---------------------------------------------------------------------

@pytest.mark.parametrize("english", list(CATALOG))
def test_every_line_is_translated_with_the_same_placeholders(english):
    for language in TRANSLATED:
        translated = CATALOG[english].get(language)
        assert translated, f"{language} missing for: {english[:60]}"
        assert fields(translated) == fields(english), f"{language} placeholders differ for: {english[:60]}"


@pytest.mark.parametrize("english", [k for k in CATALOG if "YES" in k or "SEND" in k or "APPEAL" in k])
def test_reply_words_survive_translation(english):
    # The worker must still see the word to reply with; the keywords accept it in any language.
    for word in ("YES", "SEND", "APPEAL", "NO", "STATUS", "HISTORY", "ESCALATE"):
        if f"{word} " in english or f"{word}," in english or f"{word}." in english:
            for language in TRANSLATED:
                assert word in CATALOG[english][language], f"{word} dropped from {language}: {english[:50]}"


def test_every_ladder_text_the_worker_sees_is_translated():
    ladder = load_ladder("karnataka")
    texts = ["Move to the next step if it isn't fixed by"]  # PayCheck's own reminder label
    for step in ladder.steps:
        texts += [step.name, step.how, *(d.label for d in step.deadlines)]
        if step.file_within:
            texts.append(step.file_within.label)
    missing = [t for t in texts if t not in CATALOG]
    assert not missing, missing


# --- Helpers ----------------------------------------------------------------------------------

def test_tr_fills_values_and_falls_back_to_english():
    assert tr("Hindi", "{amount} owed", amount="₹600") == "₹600 बकाया"
    assert tr("Tamil", "{amount} owed", amount="₹600") == "₹600 owed"  # no Tamil table yet
    assert tr("Hindi", "a sentence nobody translated") == "a sentence nobody translated"


def test_day_names_months_and_weekdays():
    d = date(2026, 9, 28)
    assert day(d, "English", weekday=True) == "Mon 28 Sep"
    assert day(d, "Hindi", weekday=True) == "सोमवार 28 सितंबर"
    assert day(d, "Bengali", year=True) == "28 সেপ্টেম্বর 2026"
    assert day(d, "Kannada", weekday=True) == "ಸೋಮವಾರ 28 ಸೆಪ್ಟೆಂಬರ್"


@pytest.mark.parametrize("text, language", [
    ("हिसाब दिखाओ", "Hindi"), ("হিসাব দেখাও", "Bengali"), ("ಲೆಕ್ಕ ತೋರಿಸಿ", "Kannada"),
    ("हाँ", "Hindi"), ("yes", None), ("hisaab dikhao", None), ("", None), ("123 ₹", None),
    ("mera बोनस", "Hindi"),  # mixed: more Devanagari letters than Latin
])
def test_script_language(text, language):
    assert script_language(text) == language


def test_for_speech_reads_amounts_as_words_and_drops_symbols():
    assert for_speech("• Bonus: ₹1,250 ⚠", "Hindi") == "Bonus: 1250 रुपये"
    assert for_speech("You're owed ₹600.", "English") == "You're owed 600 rupees."


def test_display_name_is_native_for_translated_languages():
    assert display_name("Hindi") == "हिंदी"
    assert display_name("Tamil") == "Tamil"
