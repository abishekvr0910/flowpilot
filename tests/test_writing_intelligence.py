"""
Unit Tests for FlowPilot Writing Intelligence Engine
Validates:
- Verbatim mode vs Polished mode
- Spoken self-corrections
- Filler word and stutter elimination
- Technical identifier conversions (camelCase, snake_case, kebab-case)
- Technical acronym canonicalization (API, JSON, PostgreSQL, CTranslate2)
- Spoken list formatting
- Spoken email and URL formatting
- Currency and percent formatting
- Style-aware terminal command punctuation
- FactGuard semantic and negation preservation
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.writing_intelligence import WritingIntelligence, FactGuard

def test_writing_intelligence():
    print("=" * 65)
    print("AUDIT TEST: WRITING INTELLIGENCE & POLISHED MODES")
    print("=" * 65)

    wi = WritingIntelligence()

    # 1. Verbatim Mode Test
    raw_speech = "um I want to schedule the meeting for Tuesday uh like you know"
    res_verb = wi.polish(raw_speech, mode="verbatim")
    print(f"[1] Verbatim Mode:\n    Raw:    '{raw_speech}'\n    Result: '{res_verb['text']}'")
    assert "um" in res_verb['text'].lower()
    assert "Tuesday" in res_verb['text']
    assert res_verb['mode'] == "verbatim"

    # 2. Polished Mode: Spoken Self-Correction
    correction_speech = "Please schedule the meeting for Tuesday — actually, Wednesday afternoon"
    res_corr = wi.polish(correction_speech, mode="polished", style="professional")
    print(f"\n[2] Self-Correction:\n    Raw:    '{correction_speech}'\n    Result: '{res_corr['text']}'")
    assert "Wednesday" in res_corr['text'], "Self-correction failed to adopt corrected value"
    assert "Tuesday" not in res_corr['text'], "Self-correction failed to discard superseded value"

    # 3. Filler and Stutter Removal
    stutter_speech = "Um, uh, we we need to, like, test the the postgres api connection"
    res_clean = wi.polish(stutter_speech, mode="polished", style="professional")
    print(f"\n[3] Filler & Stutter Removal:\n    Raw:    '{stutter_speech}'\n    Result: '{res_clean['text']}'")
    assert "um" not in res_clean['text'].lower()
    assert "uh" not in res_clean['text'].lower()
    assert "we we" not in res_clean['text'].lower()
    assert "the the" not in res_clean['text'].lower()
    assert "PostgreSQL" in res_clean['text']
    assert "API" in res_clean['text']

    # 4. Technical / Developer Identifiers
    tech_speech = "create camel case user profile and snake case get account balance"
    res_tech = wi.polish(tech_speech, mode="polished", style="developer")
    print(f"\n[4] Developer Identifiers:\n    Raw:    '{tech_speech}'\n    Result: '{res_tech['text']}'")
    assert "userProfile" in res_tech['text'], "camelCase formatting failed"
    assert "get_account_balance" in res_tech['text'], "snake_case formatting failed"

    # 5. Spoken List Formatting
    list_speech = "here are the tasks first run the audit suite second fix all bugs third package the release"
    res_list = wi.polish(list_speech, mode="polished", style="professional")
    print(f"\n[5] Spoken List Formatting:\n    Raw:    '{list_speech}'\n    Result:\n{res_list['text']}")
    assert "\n- " in res_list['text'], "List formatting failed to create bullets"

    # 6. Spoken Email and URL Formatting
    email_url_speech = "contact john dot doe at example dot com or visit https colon slash slash github dot com slash repo"
    res_email = wi.polish(email_url_speech, mode="polished", style="developer")
    print(f"\n[6] Email & URL Formatting:\n    Raw:    '{email_url_speech}'\n    Result: '{res_email['text']}'")
    assert "john.doe@example.com" in res_email['text']
    assert "https://github.com/repo" in res_email['text']

    # 7. Currency and Percent Formatting
    finance_speech = "we offered twenty five percent discount on twelve thousand dollars"
    res_fin = wi.polish(finance_speech, mode="polished", style="professional")
    print(f"\n[7] Currency & Percent Formatting:\n    Raw:    '{finance_speech}'\n    Result: '{res_fin['text']}'")
    assert "25%" in res_fin['text']
    assert "$12000" in res_fin['text'] or "$12,000" in res_fin['text']

    # 8. Fact & Negation Preservation Check
    negation_speech = "Do not deploy on Friday, never commit without tests, price is $450 on October 15"
    res_neg = wi.polish(negation_speech, mode="polished", style="professional")
    print(f"\n[8] FactGuard Preservation:\n    Raw:    '{negation_speech}'\n    Result: '{res_neg['text']}'")
    assert "not" in res_neg['text'].lower()
    assert "never" in res_neg['text'].lower()
    assert "$450" in res_neg['text']
    assert "October 15" in res_neg['text']

    # 9. Style-aware CLI Command punctuation (no trailing period)
    cli_speech = "git commit -m initial commit"
    res_cli = wi.polish(cli_speech, mode="polished", style="developer")
    print(f"\n[9] CLI Command Punctuation:\n    Raw:    '{cli_speech}'\n    Result: '{res_cli['text']}'")
    assert not res_cli['text'].endswith("."), "Developer CLI commands should not end with period"


def test_wispr_flow_spoken_commands():
    print("\n" + "=" * 65)
    print("AUDIT TEST: WISPR FLOW SPOKEN PUNCTUATION & VOICE EDITING COMMANDS")
    print("=" * 65)

    wi = WritingIntelligence()

    # 1. Punctuation commands
    punc_raw = "hello comma world question mark are you ready exclamation point"
    punc_res = wi.polish(punc_raw, mode="polished", style="professional")
    print(f"[1] Spoken Punctuation:\n    Raw:    '{punc_raw}'\n    Result: '{punc_res['text']}'")
    assert "Hello, world? Are you ready!" in punc_res['text']

    # 2. Structural commands: new line, new paragraph
    struct_raw = "line one new line line two new paragraph new block"
    struct_res = wi.polish(struct_raw, mode="polished", style="professional")
    print(f"\n[2] Structural Commands:\n    Raw:    '{struct_raw}'\n    Result:\n{struct_res['text']}")
    assert "Line one\nLine two\n\nNew block" in struct_res['text']

    # 3. Voice editing: scratch that
    scratch_raw = "this is incorrect scratch that this is the real message"
    scratch_res = wi.polish(scratch_raw, mode="polished", style="professional")
    print(f"\n[3] Voice Editing (Scratch that):\n    Raw:    '{scratch_raw}'\n    Result: '{scratch_res['text']}'")
    assert "incorrect" not in scratch_res['text']
    assert "This is the real message." in scratch_res['text']

    # 4. Voice formatting: all caps
    caps_raw = "the code is all caps secret"
    caps_res = wi.polish(caps_raw, mode="polished", style="developer")
    print(f"\n[4] Voice Casing:\n    Raw:    '{caps_raw}'\n    Result: '{caps_res['text']}'")
    assert "SECRET" in caps_res['text']

    print("\n[RESULT] Wispr Flow Spoken Commands PASSED 100%.")

def test_caret_aware_context_formatting():
    """Verify caret-aware capitalization suppression and duplicate punctuation prevention."""
    from engine.writing_intelligence import WritingIntelligence
    wi = WritingIntelligence()

    print("\n=================================================================")
    print("AUDIT TEST: CARET-AWARE CONTEXT FORMATTING")
    print("=================================================================")

    # 1. Mid-sentence capitalization suppression
    res_mid = wi.polish("we should go", mode="polished", style="professional", preceding_text="I really think ")
    print(f"[1] Mid-Sentence Insertion:\n    Preceding: 'I really think '\n    Result:    '{res_mid['text']}'")
    assert res_mid["text"].startswith("we should go"), f"Expected lowercase 'we', got {res_mid['text']}"

    # 2. Start of sentence capitalization preserved
    res_start = wi.polish("we should go", mode="polished", style="professional", preceding_text="This was great. ")
    print(f"[2] Start-Of-Sentence Insertion:\n    Preceding: 'This was great. '\n    Result:    '{res_start['text']}'")
    assert res_start["text"].startswith("We should go"), f"Expected uppercase 'We', got {res_start['text']}"

    # 2b. A list item or table cell starts a new sentence even without a full stop
    for marker in ("Notes:\n- ", "- ", "  * ", "\u2022 ", "> ", "# ", "1) ", "Name | ", "Plan\n12. "):
        res_item = wi.polish("we should go", mode="polished", style="professional", preceding_text=marker)
        assert res_item["text"].startswith("We should go"), f"After {marker!r} expected 'We', got {res_item['text']}"
    # ...but a dash inside a sentence is still a continuation
    res_dash = wi.polish("we should go", mode="polished", style="professional", preceding_text="I think - ")
    assert res_dash["text"].startswith("we should go"), f"Expected lowercase after an inline dash, got {res_dash['text']}"

    # 3. Duplicate terminal punctuation prevention
    res_dup = wi.polish("thanks very much.", mode="polished", style="professional", following_text=".")
    print(f"[3] Duplicate Punctuation Suppression:\n    Following: '.'\n    Result:    '{res_dup['text']}'")
    assert not res_dup["text"].endswith("."), f"Expected stripped trailing period, got {res_dup['text']}"

    print("[RESULT] Caret-Aware Formatting PASSED 100%.")


def test_automatic_correction_detector():
    """Verify AutomaticCorrectionDetector diff extraction, 2x occurrence threshold, and cooldown."""
    from engine.writing_intelligence import AutomaticCorrectionDetector
    import time
    detector = AutomaticCorrectionDetector(required_occurrences=2, window_days=7)
    detector.clear()

    print("\n=================================================================")
    print("AUDIT TEST: AUTOMATIC CORRECTION DETECTOR (FLUIDVOICE PARITY)")
    print("=================================================================")

    # 1. Diff pair extraction
    diff = detector.extract_diff_pair("We deployed K8s to prod.", "We deployed Kubernetes to prod.")
    print(f"[1] Diff Extraction:\n    Pair: {diff}")
    assert diff == ("K8s", "Kubernetes")

    # 2. First occurrence: no suggestion yet
    t0 = time.time()
    detector.record_occurrence("K8s", "Kubernetes", timestamp=t0)
    suggestions = detector.get_pending_suggestions(now=t0)
    print(f"[2] First Occurrence (count 1):\n    Pending: {suggestions}")
    assert len(suggestions) == 0

    # 3. Second occurrence within 7 days: surfaces as pending suggestion
    t1 = t0 + 86400  # 1 day later
    detector.record_occurrence("K8s", "Kubernetes", timestamp=t1)
    suggestions = detector.get_pending_suggestions(now=t1)
    print(f"[3] Second Occurrence (count 2 within 7d):\n    Pending: {suggestions}")
    assert len(suggestions) == 1
    assert suggestions[0]["heard"] == "K8s"
    assert suggestions[0]["corrected"] == "Kubernetes"
    assert suggestions[0]["occurrences"] == 2

    # 4. User dismissal cooldown
    detector.dismiss_suggestion("K8s", "Kubernetes", cooldown_days=7, now=t1)
    suggestions_after_dismiss = detector.get_pending_suggestions(now=t1)
    print(f"[4] After 7-Day Dismissal Cooldown:\n    Pending: {suggestions_after_dismiss}")
    assert len(suggestions_after_dismiss) == 0

    print("[RESULT] Automatic Correction Detector PASSED 100%.")


def test_universal_repetition_loop_suppression():
    print("\n" + "=" * 65)
    print("AUDIT TEST: UNIVERSAL REPETITION LOOP SUPPRESSION (WP-5)")
    print("=" * 65)
    wi = WritingIntelligence()

    # Hindi pathological loop
    hindi_raw = "नमस्ते नमस्ते नमस्ते नमस्ते दुनिया"
    hindi_res = wi.polish(hindi_raw, mode="polished", language="hi")["text"]
    print(f"[1] Hindi Loop:\n    Raw:    {hindi_raw}\n    Result: {hindi_res}")
    assert "नमस्ते नमस्ते नमस्ते" not in hindi_res
    assert "नमस्ते दुनिया" in hindi_res

    # Tamil pathological loop
    tamil_raw = "வணக்கம் வணக்கம் வணக்கம் உலகம்"
    tamil_res = wi.polish(tamil_raw, mode="polished", language="ta")["text"]
    print(f"[2] Tamil Loop:\n    Raw:    {tamil_raw}\n    Result: {tamil_res}")
    assert "வணக்கம் வணக்கம் வணக்கம்" not in tamil_res
    assert "வணக்கம் உலகம்" in tamil_res

    # English pathological loop
    en_raw = "we need the the the the update now"
    en_res = wi.polish(en_raw, mode="polished", language="en")["text"]
    print(f"[3] English Loop:\n    Raw:    {en_raw}\n    Result: {en_res}")
    assert "the the" not in en_res
    assert "We need the update now" in en_res

    print("[RESULT] Universal Repetition Loop Suppression PASSED 100%.")


def test_developer_spoken_operators_and_factguard():
    print("\n" + "=" * 65)
    print("AUDIT TEST: SPOKEN DEVELOPER OPERATORS & FACTGUARD COMPATIBILITY")
    print("=" * 65)
    wi = WritingIntelligence()

    cases = [
        ("fn add x thin arrow result", "Fn add x -> result"),
        ("items map x fat arrow x", "Items map x => x"),
        ("snake case user count colon equals 10", "user_count := 10"),
        ("std double colon vector", "std::vector"),
        ("a triple equals 42", "A === 42"),
        ("a equals equals equals 42", "A === 42"),
        ("if status equals equals equals 200 logical and ready logical or fallback", "If status === 200 && ready || fallback"),
        ("open https.colon slash slash example.com slash v1.", "Open https://example.com/v1."),
        ("open https colon slash slash example.com slash Api slash V1.", "Open https://example.com/Api/V1."),
        ("open https.colon slash slash example.com slash Api slash V1.", "Open https://example.com/Api/V1."),
        ("status not equals 200", "Status != 200"),
        ("token bang equals 0", "Token != 0"),
        ("value double question mark fallback", "Value ?? fallback"),
        ("ready double ampersand active", "Ready && active"),
        ("cached double pipe fresh", "Cached || fresh"),
    ]
    for spoken, expected in cases:
        res = wi.polish(spoken, mode="polished", style="developer")
        assert res["text"] == expected, f"Expected {expected!r} for {spoken!r}, got {res['text']!r}"

    # Terminal style keeps initial lowercase on identifiers/commands while formatting operators
    res_term = wi.polish("x thin arrow y double pipe z", mode="polished", style="terminal")
    assert res_term["text"] == "x -> y || z", res_term

    # FactGuard must still protect other negations & numeric invariants alongside 'not equals'
    res_fg = wi.polish("do not proceed if status not equals 404", mode="polished", style="developer")
    assert "not" in res_fg["text"].lower() and "!= 404" in res_fg["text"], res_fg

    # FactGuard veto test: dropping a critical negation manually still restores raw even with !=
    guarded, safe, warnings = FactGuard.validate_and_guard(
        "do not check a != 5",
        "do check a != 5",
    )
    assert not safe and guarded == "do not check a != 5", (guarded, safe, warnings)

    # Scoped retraction test: 'not equals->!=' must NOT exempt a separate 'not' in the same sentence
    guarded_mixed, safe_mixed, warnings_mixed = FactGuard.validate_and_guard(
        "do not deploy if status not equals 200",
        "do deploy if status != 200",
        retracted_negations=["not equals->!="],
    )
    assert not safe_mixed and guarded_mixed == "do not deploy if status not equals 200", (
        guarded_mixed, safe_mixed, warnings_mixed
    )

    # Multiple 'not equals' conversions without other negations remain safe
    res_multi = wi.polish("a not equals 1 and b not equals 2", mode="polished", style="developer")
    assert res_multi["text"] == "A != 1 and b != 2", res_multi

    # Ordinary navigation speech in developer style must NOT turn 'right arrow' into '->'
    res_nav = wi.polish("press the right arrow key", mode="polished", style="developer")
    assert res_nav["text"] == "Press the right arrow key", res_nav

    # Strict post-hook FactGuard must veto moved negations & swapped numbers with identical counts
    for bad_hook_out in (
        "Order 999 units, 50.",
        "Order 50 units, not 15.",
        "Do not order 15 units, 50.",
    ):
        g_hook, ok_hook, _ = FactGuard.validate_and_guard(
            "Order 15 units, not 50.",
            bad_hook_out,
            strict_post_hook=True,
        )
        assert not ok_hook and g_hook == "Order 15 units, not 50.", (bad_hook_out, g_hook, ok_hook)

    # Non-developer styles must NOT rewrite natural English prose into code operators
    res_prof = wi.polish("turn right arrow keys off and logical and check", mode="polished", style="professional")
    assert "->" not in res_prof["text"] and "&&" not in res_prof["text"], res_prof
    # Ordinary duplicate 'equals' stutters in prose must still collapse
    res_prose_eq = wi.polish("that equals equals ten", mode="polished", style="professional")
    assert res_prose_eq["text"] == "That equals ten.", res_prose_eq

    # Spoken PascalCase and CLI 'dash dash' flag formatting in code styles
    res_pascal = wi.polish("pascal case audio input device", mode="polished", style="developer")
    assert res_pascal["text"] == "AudioInputDevice", res_pascal

    res_dev_flag = wi.polish("git commit dash dash amend", mode="polished", style="developer")
    assert res_dev_flag["text"] == "Git commit --amend", res_dev_flag

    terminal_flag_cases = [
        ("git commit dash dash amend", "git commit --amend"),
        ("git commit dash dash no verify", "git commit --no-verify"),
        ("pytest dash dash dry run and check", "pytest --dry-run and check"),
        ("run dash dash limit 10", "run --limit 10"),
        ("pytest dash dash verbose dash dash quiet", "pytest --verbose --quiet"),
    ]
    for spoken, expected in terminal_flag_cases:
        res_t = wi.polish(spoken, mode="polished", style="terminal")
        assert res_t["text"] == expected, f"Expected {expected!r} for {spoken!r}, got {res_t['text']!r}"

    # Prose styles must still collapse accidental 'dash dash' stutters without CLI rewriting
    # (Note: 'make' is in KNOWN_COMMANDS so _finalize_punctuation intentionally omits a trailing period.)
    res_prose_dash = wi.polish("make a dash dash for it", mode="polished", style="professional")
    assert res_prose_dash["text"] == "Make a dash for it", res_prose_dash

    # Active-window snake_case & UPPER_SNAKE_CASE restoration with article, min-length, and URL guards
    ctx_vocab = ["resolve_audio_input", "MAX_UPLOAD_BYTES", "a_b"]
    res_ctx_snake = wi.polish("call resolve audio input", mode="polished", style="developer", context_vocabulary=ctx_vocab)
    assert "resolve_audio_input" in res_ctx_snake["text"], res_ctx_snake

    res_ctx_article = wi.polish("use the resolve audio input", mode="polished", style="developer", context_vocabulary=ctx_vocab)
    assert "the resolve audio input" in res_ctx_article["text"], res_ctx_article

    res_ctx_upper = wi.polish("increase max upload bytes to 25", mode="polished", style="developer", context_vocabulary=ctx_vocab)
    assert "MAX_UPLOAD_BYTES" in res_ctx_upper["text"] and "25" in res_ctx_upper["text"], res_ctx_upper

    res_ctx_short = wi.polish("check a b", mode="polished", style="developer", context_vocabulary=ctx_vocab)
    assert "a_b" not in res_ctx_short["text"], res_ctx_short

    res_ctx_url = wi.polish(
        "open https://example.com/Resolve_Audio_Input",
        mode="polished",
        style="developer",
        context_vocabulary=["ResolveAudioInput", "resolve_audio_input"],
    )
    assert "https://example.com/Resolve_Audio_Input" in res_ctx_url["text"], res_ctx_url

    print("[RESULT] Spoken Developer Operators & FactGuard PASSED 100%.")


if __name__ == "__main__":
    test_writing_intelligence()
    test_wispr_flow_spoken_commands()
    test_caret_aware_context_formatting()
    test_automatic_correction_detector()
    test_universal_repetition_loop_suppression()
    test_developer_spoken_operators_and_factguard()
    sys.exit(0)
