"""
FlowPilot Writing Intelligence Engine
Provides two distinct operating modes:
1. Verbatim Mode: 100% faithful transcript preservation with clean punctuation.
2. Polished Mode: Deterministic local transformation supporting:
   - Spoken self-correction resolution ("schedule it for Tuesday — actually, Wednesday" -> "schedule it for Wednesday")
   - Filler word & stutter elimination (um, uh, you know, repeated words)
   - Spoken list detection and markdown formatting
   - Technical identifier handling (camelCase, snake_case, code keywords)
   - Spoken email and URL formatting (john dot doe at company dot com -> john.doe@company.com)
   - Currency, number, and percent formatting (twenty percent -> 20%)
   - Style adaptation: Professional, Casual, Email, Developer, Concise
   - FactGuard: Strict verification of numbers, currency, dates, and negations (not, never)
"""

import os
import re
import threading
from typing import Dict, Any, List, Optional, Tuple

# Known technical glossary with accurate canonical casing
TECH_GLOSSARY = {
    "api": "API", "apis": "APIs", "json": "JSON", "http": "HTTP", "https": "HTTPS",
    "rest": "REST", "graphql": "GraphQL", "sql": "SQL", "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL", "mysql": "MySQL", "sqlite": "SQLite", "mongodb": "MongoDB",
    "html": "HTML", "css": "CSS", "javascript": "JavaScript", "typescript": "TypeScript",
    "python": "Python", "docker": "Docker", "kubernetes": "Kubernetes", "k8s": "K8s",
    "git": "Git", "github": "GitHub", "gitlab": "GitLab", "aws": "AWS", "azure": "Azure",
    "fastapi": "FastAPI", "pydantic": "Pydantic", "pyside": "PySide", "pyside6": "PySide6",
    "whisper": "Whisper", "llm": "LLM", "llms": "LLMs", "ui": "UI", "ux": "UX",
    "pr": "PR", "ci": "CI", "cd": "CD", "ci/cd": "CI/CD", "sdk": "SDK", "sdks": "SDKs",
    "url": "URL", "urls": "URLs", "uuid": "UUID", "jwt": "JWT", "oauth": "OAuth",
    "oauth2": "OAuth2", "ctranslate2": "CTranslate2",
    "whisper flow": "Wispr Flow", "wispr flow": "Wispr Flow",
    "task manager": "Task Manager", "exe": "EXE", "exes": "EXEs",
    "fail to register": "failed to register", "failed to register": "failed to register",
    "ipc": "IPC", "gui": "GUI", "cli": "CLI", "hwnd": "HWND", "win32": "Win32", "macos": "macOS"
}

# Wordy phrase replacements for Concise style
CONCISE_MAP = {
    r"\bat this point in time\b": "now",
    r"\bdue to the fact that\b": "because",
    r"\bin order to\b": "to",
    r"\bwith reference to\b": "regarding",
    r"\bfor the purpose of\b": "for",
    r"\bas a matter of fact\b": "in fact",
    r"\bat the present time\b": "currently",
    r"\bin the event that\b": "if",
    r"\buntil such time as\b": "until",
    r"\bprior to\b": "before",
    r"\bsubsequent to\b": "after"
}

try:
    from engine.language_registry import LanguageRegistry
    from engine.personalization import PersonalizationEngine
    HAS_PERSONALIZATION = True
except ImportError:
    HAS_PERSONALIZATION = False

try:
    from engine.correction_intent import CorrectionIntentResolver
    HAS_CORRECTION_INTENT = True
except ImportError:
    HAS_CORRECTION_INTENT = False

class TransformationClass:
    SAFE_FORMATTING = "SAFE_FORMATTING"
    REVIEWABLE_REWRITE = "REVIEWABLE_REWRITE"
    PROTECTED = "PROTECTED"

class FactGuard:
    """
    Validates semantic integrity between raw transcript and polished output.
    Guarantees that numbers, decimals, percentages, currency, units, dates,
    negations, CLI flags, file paths, URLs, and user dictionary phrases are strictly preserved.
    """
    CRITICAL_NEGATIONS = [
        "not", "never", "no", "cannot", "can't", "cant",
        "won't", "wont", "don't", "dont", "doesn't", "doesnt",
        "didn't", "didnt", "shouldn't", "shouldnt", "wouldn't", "wouldnt",
        "couldn't", "couldnt", "isn't", "isnt", "aren't", "arent",
        "wasn't", "wasnt", "weren't", "werent", "hasn't", "hasnt",
        "haven't", "havent", "hadn't", "hadnt", "none", "without",
        "neither", "nor", "nobody", "nothing", "nowhere"
    ]

    MULTILINGUAL_NEGATIONS = {
        "es": ["no", "nunca", "jamás", "jamas", "nadie", "nada", "ninguno", "ninguna", "sin", "tampoco"],
        "fr": ["pas", "jamais", "rien", "personne", "aucun", "aucune", "sans", "plus", "ni"],
        "de": ["nicht", "nie", "niemals", "kein", "keine", "keiner", "keines", "nichts", "niemand", "ohne", "weder"],
        "pl": ["nie", "nigdy", "nikt", "nic", "bez", "ani", "żaden", "żadna", "żadne"],
        "ta": ["இல்லை", "இல்ல", "வேண்டாம்", "கூடாது", "ஒருபோதும்"],
    }

    NUMERIC_WORD_CONFUSIONS = {
        "fifteen": "15", "fifty": "50",
        "fourteen": "14", "forty": "40",
        "thirteen": "13", "thirty": "30",
        "sixteen": "16", "sixty": "60",
        "seventeen": "17", "seventy": "70",
        "eighteen": "18", "eighty": "80",
        "nineteen": "19", "ninety": "90"
    }

    PROTECTED_UNITS = [
        "ms", "sec", "seconds", "second", "min", "minutes", "minute",
        "hours", "hour", "hr", "hrs", "mb", "gb", "tb", "kb",
        "units", "unit", "items", "item", "px", "em", "rem", "%", "percent",
        "kg", "g", "lbs", "dollars", "cents"
    ]

    STRICT_POST_HOOK_UNITS = (
        "ms", "sec", "secs", "second", "seconds", "min", "mins", "minute", "minutes",
        "hr", "hrs", "hour", "hours", "day", "days", "week", "weeks", "month", "months",
        "year", "years", "kb", "mb", "gb", "tb", "pb", "b", "byte", "bytes",
        "bps", "kbps", "mbps", "gbps", "hz", "khz", "mhz", "ghz",
        "px", "em", "rem", "pt", "dp", "sp", "kg", "g", "mg", "lb", "lbs", "oz",
        "km", "m", "cm", "mm", "mi", "miles", "ft", "feet", "in", "inch", "inches",
        "unit", "units", "item", "items", "dollar", "dollars", "cent", "cents",
        "usd", "eur", "inr", "gbp", "jpy", "%", "percent", "pct"
    )
    _STRICT_VALUE_PATTERN = re.compile(
        r"(?<![a-zA-Z0-9_])(?:[-+](?=[$¢£¥\u20a0-\u20cf]?\d))?[$¢£¥\u20a0-\u20cf]\s*\d+(?:,\d+)*(?:\.\d+)?%?"
        r"|(?<![a-zA-Z0-9_\-])[-+]\d+(?:,\d+)*(?:\.\d+)?%?"
        r"|\b\d+(?:,\d+)*(?:\.\d+)?%?"
    )
    _STRICT_UNIT_PATTERN = re.compile(
        r"(?i)(?<![a-zA-Z0-9_])((?:[-+](?=[$¢£¥\u20a0-\u20cf]?\d))?[$¢£¥\u20a0-\u20cf]?\d+(?:,\d+)*(?:\.\d+)?)\s*("
        + "(?:" + "|".join(re.escape(u) for u in sorted(STRICT_POST_HOOK_UNITS, key=len, reverse=True)) + ")"
        + r"(?:/(?:s|sec|secs|second|seconds|min|mins|minute|minutes|hr|hrs|hour|hours|h|d|day|days|wk|mo|yr|year))?"
        + r")(?=$|\s|[,\.\?!;:)\]])"
    )
    _DEV_OPERATOR_PATTERN = re.compile(r"(?:===|!==|<=|>=|==|!=|&&|\|\||=>|->|:=|::|\?\?|[<>])")

    @staticmethod
    def _normalize_exact_number_token(tok: str) -> str:
        """Preserves signs, currency symbols, decimals, and percent while stripping thousands commas."""
        compact = re.sub(r"([$¢£¥\u20a0-\u20cf])\s+(?=\d)", r"\1", (tok or "").strip())
        return re.sub(r"(?<=\d),(?=\d{3}(?:,\d{3})*(?:\.\d+)?%?$)", "", compact.lower())

    @classmethod
    def _extract_strict_values(cls, text: str) -> List[str]:
        return [
            cls._normalize_exact_number_token(tok)
            for tok in cls._STRICT_VALUE_PATTERN.findall(text or "")
        ]

    @classmethod
    def _extract_numeric_unit_pairs(cls, text: str) -> List[Tuple[str, str]]:
        # Preserve exact unit casing so MB/s vs Mb/s is never folded together.
        return [
            (cls._normalize_exact_number_token(num_tok), unit_tok)
            for num_tok, unit_tok in cls._STRICT_UNIT_PATTERN.findall(text or "")
        ]

    @classmethod
    def _extract_dev_operators(cls, text: str) -> List[str]:
        return cls._DEV_OPERATOR_PATTERN.findall(text or "")

    @classmethod
    def extract_protected_entities(
        cls,
        text: str,
        custom_terms: Optional[List[str]] = None,
        language: str = ""
    ) -> Dict[str, Any]:
        """
        Extracts structured protected tokens that must never be altered or omitted.
        """
        lower = text.lower()

        # 1. Negations (English + Multilingual Support)
        found_negations = []
        neg_candidates = list(cls.CRITICAL_NEGATIONS)
        lang_key = (language or "").lower().split("-")[0].split("_")[0]
        if lang_key in cls.MULTILINGUAL_NEGATIONS:
            neg_candidates.extend(cls.MULTILINGUAL_NEGATIONS[lang_key])
        elif not lang_key or lang_key == "auto":
            for extra_negs in cls.MULTILINGUAL_NEGATIONS.values():
                neg_candidates.extend(extra_negs)
        neg_candidates = list(dict.fromkeys(neg_candidates))
        for neg in neg_candidates:
            if re.search(r"(?:^|(?<!\w))" + re.escape(neg) + r"(?:$|(?![\w\u0B80-\u0BFF]))", lower):
                found_negations.append(neg)

        # 2. Raw Numbers, Currency, Percentages, Decimals
        raw_num_matches = re.findall(r"(\$?\d+(?:,\d+)*(?:\.\d+)?%?)", text)

        # 3. Units attached to numbers (e.g., 1450 units, 2400 ms)
        unit_pattern = r"(?i)\b(\$?\d+(?:,\d+)*(?:\.\d+)?)\s*(" + "|".join(re.escape(u) for u in cls.PROTECTED_UNITS) + r")\b"
        found_units = re.findall(unit_pattern, text)

        # 4. Spoken number confusion tokens (fifteen vs fifty)
        found_spoken_nums = {}
        for word, val in cls.NUMERIC_WORD_CONFUSIONS.items():
            if re.search(r"\b" + re.escape(word) + r"\b", lower):
                found_spoken_nums[word] = val

        # 5. CLI Flags (--dry-run, -rf)
        cli_flags = re.findall(r"(?:^|\s)(--[a-zA-Z0-9][a-zA-Z0-9_\-]*|-[a-zA-Z0-9]+)(?=\s|[,\.\?!]|$)", text)

        # 6. File paths and extensions (config_prod.json, /var/log, etc.)
        file_paths = re.findall(r"\b[a-zA-Z0-9_\-]+\.(?:json|py|exe|zip|txt|md|log|yml|yaml|toml|ini|env|csv|sh|bat|ps1|js|ts|jsx|tsx|html|css|cpp|c|h|rs|go|dll)\b|[/\\][a-zA-Z0-9_\-/\\]+", text)

        # 7. URLs
        urls = re.findall(r"https?://[^\s]+", text)

        # 8. User dictionary terms
        matched_custom = []
        if custom_terms:
            for term in custom_terms:
                if term and re.search(r"\b" + re.escape(term.lower()) + r"\b", lower):
                    matched_custom.append(term)

        return {
            "negations": found_negations,
            "raw_nums": raw_num_matches,
            "units": found_units,
            "spoken_nums": found_spoken_nums,
            "cli_flags": [f.strip() for f in cli_flags],
            "file_paths": file_paths,
            "urls": urls,
            "custom_terms": matched_custom
        }

    @classmethod
    def _extract_negation_signatures(cls, text: str, language: str = "") -> Tuple[int, List[Dict[str, Any]]]:
        """Extracts canonical negation occurrences anchored to numbers, clause index, and neighbors."""
        norm = (text or "").lower().replace("’", "'")
        contraction_map = (
            (r"\bcannot\b", "can not"),
            (r"\bcan't\b", "can not"),
            (r"\bwon't\b", "will not"),
            (r"\bdon't\b", "do not"),
            (r"\bdoesn't\b", "does not"),
            (r"\bdidn't\b", "did not"),
            (r"\bshouldn't\b", "should not"),
            (r"\bwouldn't\b", "would not"),
            (r"\bcouldn't\b", "could not"),
            (r"\bisn't\b", "is not"),
            (r"\baren't\b", "are not"),
            (r"\bwasn't\b", "was not"),
            (r"\bweren't\b", "were not"),
            (r"\bhasn't\b", "has not"),
            (r"\bhaven't\b", "have not"),
            (r"\bhadn't\b", "had not"),
        )
        for pat, repl in contraction_map:
            norm = re.sub(pat, repl, norm)

        neg_candidates = list(cls.CRITICAL_NEGATIONS)
        lang_key = (language or "").lower().split("-")[0].split("_")[0]
        if lang_key in cls.MULTILINGUAL_NEGATIONS:
            neg_candidates.extend(cls.MULTILINGUAL_NEGATIONS[lang_key])
        elif not lang_key or lang_key == "auto":
            for extra_negs in cls.MULTILINGUAL_NEGATIONS.values():
                neg_candidates.extend(extra_negs)
        single_neg_tokens = set()
        for item in neg_candidates:
            expanded = item.lower().replace("'", "")
            if item.lower().endswith("n't") or item.lower() == "cannot":
                single_neg_tokens.add("not")
            else:
                single_neg_tokens.add(expanded)

        clause_chunks = re.split(r"(?:[,;!?]+(?:\s+|$)|\.(?:\s+|$)|\b(?:and|or|but|yet|so)\b)", norm)
        tok_pat = re.compile(r"\$?\d+(?:,\d+)*(?:\.\d+)?%?|[a-z\u00C0-\u017F\u0B80-\u0BFF]+(?:_[a-z0-9]+)*")
        clauses_tokens: List[List[Tuple[str, bool, Optional[str]]]] = []
        all_nums: List[str] = []
        for chunk in clause_chunks:
            raw_toks = tok_pat.findall(chunk)
            if not raw_toks:
                continue
            ctoks: List[Tuple[str, bool, Optional[str]]] = []
            for tok in raw_toks:
                digits = re.sub(r"[^\d]", "", tok)
                is_num = bool(digits) and bool(re.match(r"^\$?\d", tok))
                norm_num = digits if is_num else None
                if is_num and norm_num is not None:
                    all_nums.append(norm_num)
                is_neg = (tok in single_neg_tokens) and not is_num
                ctoks.append((norm_num if is_num and norm_num is not None else tok, is_neg, norm_num))
            clauses_tokens.append(ctoks)

        signatures: List[Dict[str, Any]] = []
        num_idx = 0
        for c_idx, ctoks in enumerate(clauses_tokens):
            clause_non_neg = frozenset(t for t, is_neg, _ in ctoks if not is_neg)
            for t_idx, (tok, is_neg, norm_num) in enumerate(ctoks):
                if norm_num is not None:
                    num_idx += 1
                    continue
                if not is_neg:
                    continue
                right_anchor = next((t for t, n_flag, _ in ctoks[t_idx + 1:] if not n_flag), None)
                signatures.append({
                    "tok": tok,
                    "clause_idx": c_idx,
                    "nums_before": tuple(all_nums[:num_idx]),
                    "nums_after": tuple(all_nums[num_idx:]),
                    "right_anchor": right_anchor,
                    "clause_words": clause_non_neg,
                })
        return len(clauses_tokens), signatures

    @classmethod
    def validate_and_guard(
        cls,
        raw_text: str,
        polished_text: str,
        retracted_nums: Optional[List[str]] = None,
        retracted_negations: Optional[List[str]] = None,
        custom_terms: Optional[List[str]] = None,
        language: str = "",
        strict_post_hook: bool = False,
    ) -> Tuple[str, bool, List[str]]:
        """
        Validates fact preservation across negations, numbers, decimals, units,
        CLI flags, paths, URLs, and dictionary terms.
        If any protected entity was dropped or corrupted, safely restores the raw transcript.
        Returns: (final_text, is_guarded, warnings)
        """
        warnings = []
        is_safe = True
        safe_retracted_nums = [re.sub(r"[^\d]", "", n) for n in (retracted_nums or [])]
        safe_retracted_negs = [n.lower() for n in (retracted_negations or [])]

        raw_entities = cls.extract_protected_entities(raw_text, custom_terms, language=language)
        pol_entities = cls.extract_protected_entities(polished_text, custom_terms, language=language)

        # 1. Verify Negations
        not_pat = r"(?:^|(?<!\w))not(?:$|(?![\w\u0B80-\u0BFF]))"
        raw_lower = raw_text.lower().replace("’", "'")
        pol_lower = polished_text.lower().replace("’", "'")
        raw_not_count = len(re.findall(not_pat, raw_lower))
        pol_not_count = len(re.findall(not_pat, pol_lower))
        converted_neq = min(
            safe_retracted_negs.count("not equals->!="),
            max(0, polished_text.count("!=") - raw_text.count("!=")),
        )
        not_contraction_pat = r"\b(?:cannot|can't|won't|don't|doesn't|didn't|shouldn't|wouldn't|couldn't|isn't|aren't|wasn't|weren't|hasn't|haven't|hadn't)\b"
        added_neg_contractions = max(0, len(re.findall(not_contraction_pat, pol_lower)) - len(re.findall(not_contraction_pat, raw_lower)))

        for neg in raw_entities["negations"]:
            if neg in safe_retracted_negs:
                continue
            if neg == "not" and (converted_neq > 0 or added_neg_contractions > 0):
                required_not = max(0, raw_not_count - converted_neq - added_neg_contractions)
                if pol_not_count >= required_not:
                    continue
                warnings.append(
                    f"FactGuard Warning: Negation token 'not' was dropped by polishing "
                    f"(expected {required_not} remaining after != conversion, found {pol_not_count}). Enforcing raw clause."
                )
                is_safe = False
                continue
            pol_has = bool(
                re.search(r"(?:^|(?<!\w))" + re.escape(neg) + r"(?:$|(?![\w\u0B80-\u0BFF]))", polished_text.lower())
            )
            if not pol_has:
                # Check contraction equivalence
                equivs = {
                    "cannot": "can't", "can't": "cannot", "cant": "can't",
                    "do not": "don't", "don't": "do not", "dont": "don't",
                    "will not": "won't", "won't": "will not", "wont": "won't",
                    "does not": "doesn't", "doesn't": "does not", "doesnt": "doesn't",
                    "did not": "didn't", "didn't": "did not", "didnt": "didn't",
                    "is not": "isn't", "isn't": "is not", "isnt": "isn't"
                }
                eq = equivs.get(neg)
                if eq and re.search(r"\b" + re.escape(eq) + r"\b", polished_text.lower()):
                    pol_has = True

            if not pol_has:
                warnings.append(f"FactGuard Warning: Negation token '{neg}' was dropped by polishing. Enforcing raw clause.")
                is_safe = False

        # 2. Verify Numbers, Decimals & Currency
        raw_clean_nums = [re.sub(r"[^\d]", "", n) for n in raw_entities["raw_nums"]]
        pol_clean_nums = [re.sub(r"[^\d]", "", n) for n in pol_entities["raw_nums"]]
        for raw_n, clean_n in zip(raw_entities["raw_nums"], raw_clean_nums):
            if clean_n and (clean_n not in pol_clean_nums) and (clean_n not in safe_retracted_nums):
                warnings.append(f"FactGuard Warning: Numeric value '{raw_n}' was altered. Restoring accurate value.")
                is_safe = False

        # Verify unit integrity (e.g., 1450 units -> $1450 units corruption check)
        for num_str, unit_str in raw_entities["units"]:
            clean_num = re.sub(r"[^\d]", "", num_str)
            if clean_num in safe_retracted_nums:
                continue
            # If raw did NOT have $, polished must not prepend $ before a non-currency unit
            if "$" not in num_str and unit_str.lower() in ("units", "unit", "items", "item", "ms", "mb", "gb", "px"):
                comma_num = f"{int(clean_num):,}" if clean_num.isdigit() else clean_num
                pat = rf"\$\s*(?:{re.escape(clean_num)}|{re.escape(comma_num)})\s*{re.escape(unit_str)}"
                if re.search(pat, polished_text, re.IGNORECASE):
                    warnings.append(f"FactGuard Warning: Prepended '$' to non-currency unit quantity '{num_str} {unit_str}'.")
                    is_safe = False

        # Verify soundalike number confusions (15 vs 50, etc.)
        for word, val in raw_entities["spoken_nums"].items():
            confused_val = "50" if val == "15" else ("15" if val == "50" else None)
            if confused_val and (confused_val in pol_clean_nums) and (val not in pol_clean_nums):
                warnings.append(f"FactGuard Warning: Spoken number confusion detected: '{word}' ({val}) mutated to '{confused_val}'.")
                is_safe = False

        # 3. Verify CLI Flags
        for flag in raw_entities["cli_flags"]:
            if flag not in polished_text:
                warnings.append(f"FactGuard Warning: CLI flag '{flag}' was altered or dropped.")
                is_safe = False

        # 4. Verify File Paths
        for path in raw_entities["file_paths"]:
            if path not in polished_text:
                warnings.append(f"FactGuard Warning: File path '{path}' was altered or dropped.")
                is_safe = False

        # 5. Verify URLs
        for url in raw_entities["urls"]:
            clean_url = url.rstrip(".,;!?:")
            if clean_url.lower() not in polished_text.lower():
                warnings.append(f"FactGuard Warning: URL '{url}' was altered or dropped.")
                is_safe = False

        # 6. Verify User Dictionary Terms
        for term in raw_entities["custom_terms"]:
            if term.lower() not in polished_text.lower():
                warnings.append(f"FactGuard Warning: User dictionary term '{term}' was dropped.")
                is_safe = False

        # 7. Strict post-hook invariants (exact value formatting, signs, currencies,
        # case-sensitive coupled units, dev operators, ordered sequence, and moved negations)
        if strict_post_hook and is_safe:
            raw_exact_nums = cls._extract_strict_values(raw_text)
            pol_exact_nums = cls._extract_strict_values(polished_text)
            raw_num_units = cls._extract_numeric_unit_pairs(raw_text)
            pol_num_units = cls._extract_numeric_unit_pairs(polished_text)
            raw_ops = cls._extract_dev_operators(raw_text)
            pol_ops = cls._extract_dev_operators(polished_text)
            if pol_exact_nums != raw_exact_nums:
                warnings.append(
                    f"FactGuard Warning: Hook altered numeric sequence or formatting ({raw_exact_nums} -> {pol_exact_nums})."
                )
                is_safe = False
            elif pol_num_units != raw_num_units:
                warnings.append(
                    f"FactGuard Warning: Hook altered numeric unit pairing ({raw_num_units} -> {pol_num_units})."
                )
                is_safe = False
            elif pol_ops != raw_ops:
                warnings.append(
                    f"FactGuard Warning: Hook altered developer operators ({raw_ops} -> {pol_ops})."
                )
                is_safe = False
            else:
                raw_clauses, raw_sigs = cls._extract_negation_signatures(raw_text, language=language)
                pol_clauses, pol_sigs = cls._extract_negation_signatures(polished_text, language=language)
                if len(raw_sigs) != len(pol_sigs):
                    warnings.append(
                        f"FactGuard Warning: Hook altered negation count ({len(raw_sigs)} -> {len(pol_sigs)})."
                    )
                    is_safe = False
                else:
                    same_clause_count = (raw_clauses == pol_clauses)
                    for r_sig, p_sig in zip(raw_sigs, pol_sigs):
                        if (
                            r_sig["tok"] != p_sig["tok"]
                            or r_sig["nums_before"] != p_sig["nums_before"]
                            or r_sig["nums_after"] != p_sig["nums_after"]
                            or (r_sig["right_anchor"] is not None and r_sig["right_anchor"] != p_sig["right_anchor"])
                            or (same_clause_count and r_sig["clause_idx"] != p_sig["clause_idx"])
                            or (r_sig["clause_words"] and p_sig["clause_words"] and not (r_sig["clause_words"] & p_sig["clause_words"]))
                        ):
                            warnings.append("FactGuard Warning: Hook moved or altered negation clause binding.")
                            is_safe = False
                            break

        if not is_safe:
            # Fallback to raw text with basic cleanup to guarantee factual safety
            return raw_text.strip(), False, warnings

        return polished_text, True, []

    @classmethod
    def verify_invariants(cls, raw_text: str, polished_text: str) -> Dict[str, Any]:
        """Convenience helper returning structured validation verdict and warnings."""
        final_text, is_guarded, warnings = cls.validate_and_guard(raw_text, polished_text)
        return {
            "passed": is_guarded,
            "final_text": final_text,
            "warnings": warnings
        }

class WritingIntelligence:

    def __init__(self, config: Optional[Dict[str, Any]] = None, personalization: Optional[Any] = None):
        self.config = config or {}
        self.personalization = personalization or (PersonalizationEngine() if HAS_PERSONALIZATION else None)

    def polish(
        self,
        raw_text: str,
        mode: str = "polished",
        style: str = "professional",
        dialect: str = "",
        language: str = "",
        preceding_text: Optional[str] = None,
        following_text: Optional[str] = None,
        context_vocabulary: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Main processing method.
        Returns dict containing:
        - 'text': final output text
        - 'raw_text': original untouched transcript
        - 'mode': verbatim or polished
        - 'style': chosen style
        - 'changes_applied': list of modifications made
        """
        if not raw_text or not raw_text.strip():
            return {"text": "", "raw_text": "", "mode": mode, "style": style, "changes_applied": []}

        raw = raw_text.strip()
        changes = []

        # Determine effective language and dialect
        effective_lang = (language or self.config.get("language", "auto")).lower()
        lang_prefix = effective_lang.split("-")[0].split("_")[0]

        # Automatic dialect deduction if not explicitly provided
        active_dialect = dialect or self.config.get("dialect", "")
        if not active_dialect and HAS_PERSONALIZATION:
            if lang_prefix == "fr":
                active_dialect = "fr"
            elif effective_lang in ("de-ch", "swiss_german", "swiss"):
                active_dialect = "de-ch"
            elif effective_lang in ("en-gb", "uk", "british"):
                active_dialect = "en-GB"

        # --- MODE A: VERBATIM MODE ---
        if mode == "verbatim":
            cleaned = self._clean_basic_spacing(raw)
            if self.personalization:
                cleaned, dict_ch = self.personalization.apply_dictionary(cleaned, language=effective_lang, profile=style)
                if dict_ch:
                    changes.extend(dict_ch)
            return {
                "text": cleaned,
                "raw_text": raw,
                "mode": "verbatim",
                "style": "verbatim",
                "changes_applied": ["Verbatim faithful preservation"] + changes
            }

        # --- MODE B: POLISHED MODE ---
        text = raw

        # 1. Resolve spoken self-corrections
        corrected_text, had_self_correction, retracted_nums, retracted_negs = self._resolve_self_corrections(
            text, language=effective_lang
        )
        if had_self_correction:
            changes.append("Resolved spoken self-correction")
            text = corrected_text

        # 2. Format spoken emails and URLs (before spoken commands so 'colon slash slash' is preserved)
        text, url_changes = self._format_spoken_emails_and_urls(text)
        if url_changes:
            changes.extend(url_changes)

        # 3. Wispr Flow Spoken Punctuation and Voice Commands (Multilingual)
        text, voice_changes, cmd_retracted_nums, cmd_retracted_negs = self._apply_spoken_commands(
            text, style=style, language=effective_lang, return_retractions=True
        )
        if voice_changes:
            changes.extend(voice_changes)
        if cmd_retracted_nums:
            retracted_nums.extend(cmd_retracted_nums)
        if cmd_retracted_negs:
            retracted_negs.extend(cmd_retracted_negs)

        # 4. Remove speech fillers and stutters (language-aware, preserving structural newlines)
        de_fillered, had_fillers = self._remove_fillers_and_stutters(
            text,
            language=effective_lang,
            preserve_triple_equals=(style in ("developer", "technical", "terminal")),
        )
        if had_fillers:
            changes.append("Removed filler words & stutters")
            text = de_fillered

        # 4. Format numbers, percentages, and currencies
        text, num_changes = self._format_currencies_and_percentages(text)
        if num_changes:
            changes.extend(num_changes)

        # 5. Format spoken developer operators & technical identifiers in code styles
        if style in ("developer", "technical", "terminal"):
            text, op_changes, op_retracted_negs = self._format_spoken_operators(text)
            if op_changes:
                changes.extend(op_changes)
            if op_retracted_negs:
                retracted_negs.extend(op_retracted_negs)
            text, tech_changes = self._format_code_identifiers(text)
            if tech_changes:
                changes.extend(tech_changes)

        # 6. Canonicalize known technical acronyms and active-window context symbols
        text = self._canonicalize_tech_terms(text, style=style)
        if context_vocabulary:
            text, ctx_changes = self._apply_context_vocabulary(text, context_vocabulary)
            if ctx_changes:
                changes.extend(ctx_changes)

        # 7. Apply Personal Dictionary aliases & casing
        if self.personalization:
            text, dict_changes = self.personalization.apply_dictionary(text, language=effective_lang, profile=style)
            if dict_changes:
                changes.extend(dict_changes)

        # 8. Apply regional dialect rules if specified
        if active_dialect and HAS_PERSONALIZATION:
            text = LanguageRegistry.apply_dialect_rules(text, active_dialect)

        # 9. Spoken list formatting (skip in terminal style)
        if style != "terminal":
            formatted_list, is_list = self._format_spoken_lists(text)
            if is_list:
                changes.append("Formatted spoken list items")
                text = formatted_list

        # 10. Apply style-specific transformations
        if style == "concise":
            text, had_concise = self._apply_concise(text)
            if had_concise:
                changes.append("Applied concise phrasing")
        elif style == "email":
            text, had_email = self._format_email(text)
            if had_email:
                changes.append("Formatted email structure")
        elif style == "professional":
            text = self._apply_professional(text)

        # 11. Final punctuation and capitalization cleanup (style-aware and caret-aware)
        text = self._finalize_punctuation(
            text, style=style, preceding_text=preceding_text, following_text=following_text
        )

        # 12. FactGuard semantic verification (Multilingual)
        custom_terms = self.personalization.get_terms_list(language=effective_lang, profile=style) if self.personalization else None
        final_guarded, is_fact_safe, fact_warnings = FactGuard.validate_and_guard(
            raw, text, retracted_nums=retracted_nums, retracted_negations=retracted_negs, custom_terms=custom_terms, language=effective_lang
        )
        if not is_fact_safe:
            changes.extend(fact_warnings)
            text = final_guarded

        return {
            "text": text,
            "raw_text": raw,
            "mode": "polished",
            "style": style,
            "changes_applied": changes
        }

    def _clean_basic_spacing(self, text: str) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        if text and text[0].islower():
            text = text[0].upper() + text[1:]
        return text

    def _resolve_self_corrections(
        self,
        text: str,
        language: str = ""
    ) -> Tuple[str, bool, List[str], List[str]]:
        """
        Resolves spoken self-corrections like:
        - 'schedule it for Tuesday - actually, Wednesday' -> 'schedule it for Wednesday'
        - 'budget is 5000 - actually 6000 dollars' -> 'budget is 6000 dollars'
        - 'send 5 copies, no wait, 10 copies' -> 'send 10 copies'
        - 'meet at 2:00, or rather, 3:00' -> 'meet at 3:00'
        - 'do not deploy, actually, do deploy' -> 'do deploy'
        - 'send this to John sorry Jane' -> 'send this to Jane'
        - 'we have five wait six members' -> 'we have six members'
        - 'meet at 2 never mind 3' -> 'meet at 3'

        The heavy lifting lives in ``engine.correction_intent.CorrectionIntentResolver``,
        which resolves every correction in an utterance and refuses to
        supersede a function word (so "I actually enjoyed the movie" survives
        intact).

        Returns: (corrected_text, had_self_correction, retracted_nums, retracted_negs)
        """
        if not HAS_CORRECTION_INTENT:
            return text, False, [], []

        resolver = CorrectionIntentResolver(language=language)
        corrected, nums, negs, applied = resolver.resolve(text)
        if not applied:
            return text, False, [], []
        return corrected, True, nums, negs

    def _apply_spoken_commands(
        self,
        text: str,
        style: str = "professional",
        language: str = "en",
        return_retractions: bool = False,
    ):
        """
        Wispr Flow Spoken Punctuation and Voice Commands Engine:
        - Voice editing: 'scratch that' / 'delete that' (erases preceding sentence or clause)
        - Voice editing: 'scratch last word' / 'delete last word' (erases preceding word)
        - Voice casing: 'all caps [word]'
        - Voice structure: 'new paragraph', 'new line', 'tab' (supports English, Spanish, French, German)
        - Spoken punctuation: comma, period, question mark, exclamation point, colon, semicolon, ellipsis, quotes, parens
        """
        changes: List[str] = []
        cmd_retracted_nums: List[str] = []
        cmd_retracted_negs: List[str] = []
        lang_prefix = (language or "en").lower().split("-")[0].split("_")[0]

        # 1. Voice Editing: "scratch that", "delete that", "cancel that"
        scratch_pat = r"(?:^|[.!?\n])\s*[^.!?\n]+?\s+(?:scratch that|delete that|cancel that)\b"
        if re.search(scratch_pat, text, flags=re.IGNORECASE):
            for m in re.finditer(scratch_pat, text, flags=re.IGNORECASE):
                erased = m.group(0)
                erased_ents = FactGuard.extract_protected_entities(erased, language=language)
                cmd_retracted_nums.extend(erased_ents["raw_nums"])
                cmd_retracted_negs.extend(erased_ents["negations"])
            text = re.sub(scratch_pat, "", text, flags=re.IGNORECASE)
            changes.append("Executed voice editing: scratch that")

        # "scratch last word", "delete last word"
        scratch_word_pat = r"\b\S+\s+(?:scratch last word|delete last word)\b"
        if re.search(scratch_word_pat, text, flags=re.IGNORECASE):
            for m in re.finditer(scratch_word_pat, text, flags=re.IGNORECASE):
                erased = m.group(0)
                erased_ents = FactGuard.extract_protected_entities(erased, language=language)
                cmd_retracted_nums.extend(erased_ents["raw_nums"])
                cmd_retracted_negs.extend(erased_ents["negations"])
            text = re.sub(scratch_word_pat, "", text, flags=re.IGNORECASE)
            changes.append("Executed voice editing: scratch last word")

        # 2. Voice Casing: "all caps [word]"
        if re.search(r"\ball caps\s+([a-zA-Z0-9_-]+)\b", text, flags=re.IGNORECASE):
            text = re.sub(r"\ball caps\s+([a-zA-Z0-9_-]+)\b", lambda m: m.group(1).upper(), text, flags=re.IGNORECASE)
            changes.append("Formatted: all caps")

        # 3. Structural Commands: "new paragraph", "new line", "tab" (Multilingual)
        if re.search(r"\b(?:new paragraph|new para|nuevo p[aá]rrafo|nouveau paragraphe|neuer absatz)\b", text, flags=re.IGNORECASE):
            text = re.sub(r"\s*\b(?:new paragraph|new para|nuevo p[aá]rrafo|nouveau paragraphe|neuer absatz)\b\s*", "\n\n", text, flags=re.IGNORECASE)
            changes.append("Inserted new paragraph")

        if re.search(r"\b(?:new line|newline|nueva l[ií]nea|nouvelle ligne|neue zeile)\b", text, flags=re.IGNORECASE):
            text = re.sub(r"\s*\b(?:new line|newline|nueva l[ií]nea|nouvelle ligne|neue zeile)\b\s*", "\n", text, flags=re.IGNORECASE)
            changes.append("Inserted new line")

        if re.search(r"\b(?:press tab|tab key|insert tab)\b", text, flags=re.IGNORECASE):
            text = re.sub(r"\s*\b(?:press tab|tab key|insert tab)\b\s*", "\t", text, flags=re.IGNORECASE)
            changes.append("Inserted tab")

        # 4. Spoken Punctuation (English + Native Spanish/French/German)
        # Order compound expressions (semicolon, colon, question mark) before single-word tokens (comma, period)
        dev_style = style in ("developer", "technical", "terminal")
        colon_pat = (
            r"\s*(?<!\bdouble\s)\b(?:colon|dos puntos|deux points|doppelpunkt)\b(?!\s*(?://|slash\s+slash|equals?\b))"
            if dev_style else
            r"\s*\b(?:colon|dos puntos|deux points|doppelpunkt)\b(?!\s*//|\s*slash\s*slash)"
        )
        question_pat = (
            r"\s*(?<!\bdouble\s)\b(?:question mark|signo de interrogaci[oó]n|point d'interrogation|fragezeichen)\b"
            if dev_style else
            r"\s*\b(?:question mark|signo de interrogaci[oó]n|point d'interrogation|fragezeichen)\b"
        )
        punc_patterns = [
            (r"\s*\b(?:semicolon|punto y coma|point-virgule|semikolon|strichpunkt)\b", ";", "semicolon"),
            (colon_pat, ":", "colon"),
            (question_pat, "?", "question mark"),
            (r"\s*\b(?:exclamation mark|exclamation point|signo de exclamaci[oó]n|signo de admiraci[oó]n|point d'exclamation|ausrufezeichen)\b", "!", "exclamation point"),
            (r"\s*\b(?:comma|coma|virgule|komma)\b", ",", "comma"),
            (r"\s*\b(?:ellipsis|dot dot dot|puntos suspensivos|points de suspension|auslassungspunkte)\b", "...", "ellipsis"),
            (r"\b(?:open quote|abrir comillas|ouvrez les guillemets|anf[uü]hrungszeichen unten)\s*", '"', "open quote"),
            (r"\s*(?:close quote|cerrar comillas|fermez les guillemets|anf[uü]hrungszeichen oben)\b", '"', "close quote"),
            (r"\b(?:open paren|open parenthesis|abrir par[eé]ntesis|ouvrir la parenth[eè]se|klammer auf)\s*", "(", "open paren"),
            (r"\s*(?:close paren|close parenthesis|cerrar par[eé]ntesis|fermer la parenth[eè]se|klammer zu)\b", ")", "close paren"),
            (r"\b(?:open bracket|abrir corchete|ouvrir le crochet|eckige klammer auf)\s*", "[", "open bracket"),
            (r"\s*(?:close bracket|cerrar corchete|fermer le crochet|eckige klammer zu)\b", "]", "close bracket"),
            (r"(?<!\ba)\s*\b(?:period|full stop)\b(?!\s+(?:of|time|duration|cycle))", ".", "period")
        ]

        if lang_prefix == "es":
            punc_patterns.append((r"\s*\bpunto\b(?!\s+(?:de|y|com|net|org))", ".", "period"))
        elif lang_prefix == "fr":
            punc_patterns.append((r"\s*\bpoint\b(?!\s+(?:de|virgule|com|net|org))", ".", "period"))
        elif lang_prefix == "de":
            punc_patterns.append((r"\s*\bpunkt\b(?!\s+(?:der|des|com|net|org))", ".", "period"))

        for pat, repl, label in punc_patterns:
            if re.search(pat, text, flags=re.IGNORECASE):
                text = re.sub(pat, repl, text, flags=re.IGNORECASE)
                changes.append(f"Formatted spoken {label}")

        # Clean spacing around punctuation
        text = re.sub(r"\s+([,.:;?!])", r"\1", text)
        text = re.sub(r"\(\s+", "(", text)
        text = re.sub(r"\s+\)", ")", text)

        # Capitalize after sentence-ending punctuation (. ? !)
        text = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)

        # Capitalize after structural newlines if not terminal style
        if style != "terminal" and "\n" in text:
            lines = text.split("\n")
            cleaned_lines = [lines[0]]
            for l in lines[1:]:
                if l and l[0].islower():
                    l = l[0].upper() + l[1:]
                cleaned_lines.append(l)
            text = "\n".join(cleaned_lines)

        if return_retractions:
            return text.strip(), changes, cmd_retracted_nums, cmd_retracted_negs
        return text.strip(), changes

    def _remove_fillers_and_stutters(
        self,
        text: str,
        language: str = "en",
        preserve_triple_equals: bool = False,
    ) -> Tuple[str, bool]:
        original = text
        lang_prefix = (language or "en").lower().split("-")[0].split("_")[0]

        # 1. Language-aware filler sounds
        if lang_prefix == "de":
            # In German, 'er' means 'he' and must NEVER be stripped as filler
            filler_pattern = r"(?i)\b(äh|ähm|uh|um)\b[,]?\s*"
        elif lang_prefix == "fr":
            filler_pattern = r"(?i)\b(euh|euhm|hum|bah)\b[,]?\s*"
        elif lang_prefix == "es":
            filler_pattern = r"(?i)\b(eh|este|mmm)\b[,]?\s*"
        elif lang_prefix in ("ar", "zh", "ja", "ko", "hi", "ru"):
            filler_pattern = None
        else:
            # Standard English fillers
            filler_pattern = r"(?i)\b(um|uh|uhh|er|ah|erm)\b[,]?\s*"

        if filler_pattern:
            text = re.sub(filler_pattern, "", text)

        # 2. Remove hesitation "like," when used as filler (English only)
        if lang_prefix in ("en", "auto"):
            text = re.sub(r"(?i)(?<=\w)\s*,?\s*like,\s*(?=\w)", " ", text)
            text = re.sub(r"(?i)\b(you know|I mean)\b[,]?\s*", "", text)

        # Preserve spoken "equals equals equals" and "dash dash" in code styles so
        # stutter/loop cleanup doesn't strip them before operator/flag formatting.
        triple_eq_sentinel: Optional[str] = None
        if preserve_triple_equals and re.search(r"(?i)\bequals\s+equals\s+equals\b", text):
            candidate = "__FP_TRIPLE_EQUALS__"
            while candidate in text:
                candidate = f"_{candidate}_"
            triple_eq_sentinel = candidate
            text = re.sub(r"(?i)\bequals\s+equals\s+equals\b", triple_eq_sentinel, text)

        double_dash_sentinel: Optional[str] = None
        if preserve_triple_equals and re.search(r"(?i)\bdash\s+dash\b", text):
            candidate = "__FP_DOUBLE_DASH__"
            while candidate in text:
                candidate = f"_{candidate}_"
            double_dash_sentinel = candidate
            text = re.sub(r"(?i)\bdash\s+dash\b", double_dash_sentinel, text)

        # 3. Remove stuttered duplicate words
        # In French, 'nous nous' and 'vous vous' are reflexive verbs ('nous nous sommes')
        # In German, 'sie sie' is grammatical
        # In Spanish, 'se se', 'te te'
        if lang_prefix == "fr":
            stutter_pattern = r"(?i)\b(?!slash|nous|vous\b)([a-zA-Z\u00C0-\u017F]+)\s+\1\b"
        elif lang_prefix == "de":
            stutter_pattern = r"(?i)\b(?!slash|sie\b)([a-zA-Z\u00C0-\u017F]+)\s+\1\b"
        elif lang_prefix == "es":
            stutter_pattern = r"(?i)\b(?!slash|se|te\b)([a-zA-Z\u00C0-\u017F]+)\s+\1\b"
        elif lang_prefix in ("ar", "zh", "ja", "ko", "hi"):
            stutter_pattern = None
        else:
            stutter_pattern = r"(?i)\b(?!slash\b)([a-zA-Z]+)\s+\1\b"

        if stutter_pattern:
            text = re.sub(stutter_pattern, r"\1", text)
            text = re.sub(stutter_pattern, r"\1", text)

        # 4. Universal repetition loop suppression (collapses pathological 3+ token loops across all languages)
        phrase_loop_pattern = r"(?u)(?:^|\s)(.{3,35}?)(?:\s+\1){2,}(?=\s|$)"
        text = re.sub(phrase_loop_pattern, r" \1", text)
        loop_pattern = r"(?u)(?:^|\s)(\S+)(?:\s+\1){2,}(?=\s|$)"
        text = re.sub(loop_pattern, r" \1", text)

        if triple_eq_sentinel is not None:
            text = text.replace(triple_eq_sentinel, "equals equals equals")
        if double_dash_sentinel is not None:
            text = text.replace(double_dash_sentinel, "dash dash")

        text = re.sub(r"[^\S\r\n]+", " ", text).strip()
        return text, (text != original)

    def _format_spoken_emails_and_urls(self, text: str) -> Tuple[str, List[str]]:
        changes = []

        # Emails: "X dot Y at Z dot com" -> "X.Y@Z.com"
        def email_repl(m):
            user_part = m.group(1).replace(" dot ", ".").replace(" ", "")
            domain = m.group(2).replace(" dot ", ".").replace(" ", "")
            tld = m.group(3).lower()
            formatted = f"{user_part}@{domain}.{tld}".lower()
            changes.append(f"Formatted email: {formatted}")
            return formatted

        text = re.sub(
            r"(?i)\b([a-zA-Z0-9]+(?:\s+dot\s+[a-zA-Z0-9]+)*)\s+at\s+([a-zA-Z0-9]+(?:\s+dot\s+[a-zA-Z0-9]+)*)\s+dot\s+(com|org|net|edu|gov|io|ai|dev)\b",
            email_repl,
            text
        )

        # URLs: "https colon slash slash X dot com slash path" (including Whisper's "https.colon")
        def url_repl(m):
            proto = m.group(1).lower()
            domain = re.sub(r"(?i)\s+dot\s+", ".", m.group(2)).replace(" ", "").lower()
            path = m.group(3) if m.group(3) else ""
            if path:
                slash_norm = re.sub(r"(?i)\s+slash\s+", "/", path.strip())
                clean_path = "/" + re.sub(r"\s+", "-", slash_norm)
            else:
                clean_path = ""
            res = f"{proto}://{domain}{clean_path}"
            changes.append(f"Formatted URL: {res}")
            return res

        text = re.sub(
            r"(?i)\b(https?)(?:\s*[\.,:]\s*|\s+)colon\s+slash\s+slash\s+([a-zA-Z0-9\-\.]+(?:\s+dot\s+[a-zA-Z0-9\-\.]+)*)(?:\s+slash\s+([a-zA-Z0-9\-\s]+))?",
            url_repl,
            text
        )

        return text, changes

    @staticmethod
    def _words_to_num(phrase: str) -> Optional[int]:
        units = {
            "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
            "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
            "nineteen": 19
        }
        tens = {
            "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
            "eighty": 80, "ninety": 90
        }
        scales = {"hundred": 100, "thousand": 1000, "million": 1000000}
        words = phrase.lower().replace("-", " ").split()
        if not words:
            return None
        current, total = 0, 0
        for w in words:
            if w in units:
                current += units[w]
            elif w in tens:
                current += tens[w]
            elif w in scales:
                scale = scales[w]
                if current == 0:
                    current = 1
                if scale == 100:
                    current *= 100
                else:
                    total += current * scale
                    current = 0
            else:
                return None
        return total + current

    def _format_currencies_and_percentages(self, text: str) -> Tuple[str, List[str]]:
        changes = []
        num_words = r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million"

        # 1. Percentages (digits or spoken words)
        def pct_repl(m):
            val = m.group(1).strip()
            num = int(val) if val.isdigit() else self._words_to_num(val)
            if num is not None:
                changes.append("Formatted percentage")
                return f"{num}%"
            return m.group(0)

        text = re.sub(rf"(?i)\b((?:(?:{num_words}|\d+)(?:[\s\-]+(?:{num_words}|\d+))*))\s*percent\b", pct_repl, text)

        # 2. Currencies: Dollars (digits or spoken words)
        def dollar_repl(m):
            val = m.group(1).strip()
            clean_digits = re.sub(r"[^\d]", "", val)
            num = int(clean_digits) if clean_digits else self._words_to_num(val)
            if num is not None:
                changes.append("Formatted currency ($)")
                return f"${num:,}" if num >= 1000 else f"${num}"
            return m.group(0)

        text = re.sub(rf"(?i)\b((?:(?:{num_words}|\d+(?:,\d+)*)(?:[\s\-]+(?:{num_words}|\d+))*))\s*dollars\b", dollar_repl, text)

        # 3. Time formatting (e.g., 10AM, 10 a.m., 10pm -> 10 AM, 10 PM)
        def time_repl(m):
            hr = m.group(1)
            meridiem = m.group(2).replace(".", "").upper()
            return f"{hr} {meridiem}"

        text = re.sub(r"(?i)\b(\d{1,2}(?::\d{2})?)\s*(a\.m\.|p\.m\.|am\b|pm\b)", time_repl, text)

        return text, changes

    def _format_spoken_operators(self, text: str) -> Tuple[str, List[str], List[str]]:
        """Formats spoken programming operators in developer/technical/terminal styles."""
        changes: List[str] = []
        retracted_negs: List[str] = []

        # Ordered from longer/specific phrases to shorter forms
        operator_rules = [
            (r"\b(?:triple equals?|strict equals?|equals\s+equals\s+equals)\b", " === ", False, "triple equals (===)"),
            (r"\b(?:bang equals?|exclamation equals?)\b", " != ", False, "not-equals (!=)"),
            (r"\bnot equals\b", " != ", True, "not-equals (!=)"),
            (r"\b(?:walrus operator|colon equals?)\b", " := ", False, "walrus operator (:=)"),
            (r"\b(?:double colon|scope operator)\b", "::", False, "scope operator (::)"),
            (r"\b(?:fat arrow|double arrow|lambda arrow|hash rocket)\b", " => ", False, "fat arrow (=>)"),
            (r"\b(?:thin arrow|skinny arrow|arrow operator|dash greater than)\b", " -> ", False, "arrow (->)"),
            (r"\b(?:double question mark|nullish coalescing(?:\s+operator)?)\b", " ?? ", False, "nullish coalescing (??)"),
            (r"\b(?:double ampersand|ampersand ampersand|logical and)\b", " && ", False, "logical and (&&)"),
            (r"\b(?:double pipe|pipe pipe|double vertical bar|logical or)\b", " || ", False, "logical or (||)"),
        ]

        for pat, replacement, retracts_not, label in operator_rules:
            full_pat = rf"[ \t]*(?:{pat})[ \t]*"
            text, count = re.subn(full_pat, replacement, text, flags=re.IGNORECASE)
            if count > 0:
                changes.append(f"Formatted spoken operator: {label}")
                if retracts_not:
                    retracted_negs.extend(["not equals->!="] * count)

        if changes:
            text = re.sub(r"[ \t]{2,}", " ", text).strip()

        return text, changes, retracted_negs

    def _format_code_identifiers(self, text: str) -> Tuple[str, List[str]]:
        changes = []
        op_boundary = r"\s+(?:and|or|then|pascal case|snake case|kebab case|dash dash)\b|\s*(?:->|=>|:=|::|===|!=|\?\?|&&|\|\|)|[,\.\?!]|$"

        # camel case <words>
        def camel_rep(m):
            words = m.group(1).strip().split()
            if not words:
                return ""
            res = words[0].lower() + "".join(w.capitalize() for w in words[1:])
            changes.append(f"Formatted camelCase: {res}")
            return res

        text = re.sub(
            rf"(?i)\bcamel case\s+([a-zA-Z0-9]+(?:\s+[a-zA-Z0-9]+)*?)(?={op_boundary})",
            camel_rep,
            text
        )

        # pascal case <words>
        def pascal_rep(m):
            words = m.group(1).strip().split()
            if not words:
                return ""
            res = "".join(w.capitalize() for w in words)
            changes.append(f"Formatted PascalCase: {res}")
            return res

        pascal_boundary = r"\s+(?:and|or|then|camel case|snake case|kebab case|dash dash)\b|\s*(?:->|=>|:=|::|===|!=|\?\?|&&|\|\|)|[,\.\?!]|$"
        text = re.sub(
            rf"(?i)\bpascal case\s+([a-zA-Z0-9]+(?:\s+[a-zA-Z0-9]+)*?)(?={pascal_boundary})",
            pascal_rep,
            text
        )

        # snake case <words>
        def snake_rep(m):
            words = m.group(1).strip().split()
            res = "_".join(w.lower() for w in words)
            changes.append(f"Formatted snake_case: {res}")
            return res

        snake_boundary = r"\s+(?:and|or|then|camel case|pascal case|kebab case|dash dash)\b|\s*(?:->|=>|:=|::|===|!=|\?\?|&&|\|\|)|[,\.\?!]|$"
        text = re.sub(
            rf"(?i)\bsnake case\s+([a-zA-Z0-9]+(?:\s+[a-zA-Z0-9]+)*?)(?={snake_boundary})",
            snake_rep,
            text
        )

        # kebab case <words>
        def kebab_rep(m):
            words = m.group(1).strip().split()
            res = "-".join(w.lower() for w in words)
            changes.append(f"Formatted kebab-case: {res}")
            return res

        kebab_boundary = r"\s+(?:and|or|then|camel case|pascal case|snake case|dash dash)\b|\s*(?:->|=>|:=|::|===|!=|\?\?|&&|\|\|)|[,\.\?!]|$"
        text = re.sub(
            rf"(?i)\bkebab case\s+([a-zA-Z0-9]+(?:\s+[a-zA-Z0-9]+)*?)(?={kebab_boundary})",
            kebab_rep,
            text
        )

        # dash dash <1..3 words> -> --kebab-flag
        flag_word = r"(?!(?:and|or|then|with|to|from|in|on|at|for|is|are|the|a|an|camel|pascal|snake|kebab|dash)\b)[a-zA-Z][a-zA-Z0-9]*"
        flag_pat = rf"(?i)\bdash\s+dash\s+({flag_word}(?:\s+{flag_word}){{0,2}})\b"

        def flag_rep(m):
            words = m.group(1).strip().split()
            res = "--" + "-".join(w.lower() for w in words)
            changes.append(f"Formatted CLI flag: {res}")
            return res

        text = re.sub(flag_pat, flag_rep, text)

        return text, changes

    def _canonicalize_tech_terms(self, text: str, style: str = "professional") -> str:
        def _canon_prose_segment(seg: str) -> str:
            # Spoken executable files and extensions (e.g. "EXC file", "dot exe")
            seg = re.sub(r"(?i)\b(?:exc|e\s*x\s*c|exe)\s+file(s?)\b", r".exe file\1", seg)
            seg = re.sub(
                r"(?i)\bdot\s+(exe|py|json|yaml|yml|md|txt|csv|ts|js|html|css|rs|go|cpp|c|h|sh|bat|ps1|zip|tar|gz)\b",
                lambda m: f".{m.group(1).lower()}",
                seg,
            )

            for lower_term, canonical in TECH_GLOSSARY.items():
                if style == "terminal" and lower_term in ("git", "docker", "python", "sql", "html", "css"):
                    continue
                pattern = rf"(?i)(?<![\.\/])\b{re.escape(lower_term)}\b"
                seg = re.sub(pattern, canonical, seg)
            return seg

        # Apply tech-term casing only outside URLs; inside URLs lowercase only scheme + host
        # so path/query casing (e.g. /Api/V1) is preserved.
        parts = re.split(r"(?i)(https?://[^\s]+)", text)
        out_parts: List[str] = []
        for idx, part in enumerate(parts):
            if idx % 2 == 1:
                out_parts.append(re.sub(r"(?i)^(https?://[^/?#]+)", lambda m: m.group(1).lower(), part))
            else:
                out_parts.append(_canon_prose_segment(part))
        return "".join(out_parts)

    def _apply_context_vocabulary(self, text: str, context_vocabulary: List[str]) -> Tuple[str, List[str]]:
        """Restores exact identifier casing and spoken multi-word symbols harvested from the active window."""
        changes: List[str] = []
        segments = re.split(r"(?i)(https?://[^\s]+)", text)
        out_segments: List[str] = []
        for idx, seg in enumerate(segments):
            if idx % 2 == 1:
                out_segments.append(seg)
                continue
            for sym in context_vocabulary:
                if not sym or len(sym) < 3:
                    continue
                # 1. Exact single-token casing restoration
                single_pat = rf"\b{re.escape(sym)}\b"
                if re.search(single_pat, seg, flags=re.IGNORECASE):
                    new_seg = re.sub(single_pat, sym, seg, flags=re.IGNORECASE)
                    if new_seg != seg:
                        changes.append(f"Restored context symbol: {sym}")
                        seg = new_seg

                # 2. Spoken multi-word restoration for CamelCase / PascalCase identifiers (e.g., "onnx asr harness" -> "OnnxASRHarness")
                if "_" not in sym and any(ch.isupper() for ch in sym[1:]):
                    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+", sym)
                    if 2 <= len(parts) <= 5:
                        spoken_seq = r"\s+".join(re.escape(p) for p in parts)
                        multi_pat = rf"(?:(\b(?:the|a|an)\s+))?\b({spoken_seq})\b"
                        if re.search(multi_pat, seg, flags=re.IGNORECASE):
                            new_seg = re.sub(
                                multi_pat,
                                lambda m, target=sym: m.group(0) if m.group(1) else target,
                                seg,
                                flags=re.IGNORECASE,
                            )
                            if new_seg != seg:
                                changes.append(f"Formatted spoken context symbol: {sym}")
                                seg = new_seg
                # 3. Spoken multi-word restoration for snake_case and UPPER_SNAKE_CASE symbols
                elif "_" in sym:
                    parts = [p for p in sym.split("_") if p]
                    if (
                        2 <= len(parts) <= 5
                        and all(p.isalnum() for p in parts)
                        and sum(len(p) for p in parts) >= 6
                        and any(len(p) >= 3 for p in parts)
                    ):
                        spoken_seq = r"\s+".join(re.escape(p) for p in parts)
                        multi_pat = rf"(?:(\b(?:the|a|an)\s+))?\b({spoken_seq})\b"
                        if re.search(multi_pat, seg, flags=re.IGNORECASE):
                            new_seg = re.sub(
                                multi_pat,
                                lambda m, target=sym: m.group(0) if m.group(1) else target,
                                seg,
                                flags=re.IGNORECASE,
                            )
                            if new_seg != seg:
                                changes.append(f"Formatted spoken context symbol: {sym}")
                                seg = new_seg
            out_segments.append(seg)
        return "".join(out_segments), changes

    def _format_spoken_lists(self, text: str) -> Tuple[str, bool]:
        ordinals = [
            (r"(?i)\b(?:first|firstly|number one)\b[:,]?", "\n- "),
            (r"(?i)\b(?:second|secondly|number two)\b[:,]?", "\n- "),
            (r"(?i)\b(?:third|thirdly|number three)\b[:,]?", "\n- "),
            (r"(?i)\b(?:fourth|fourthly|number four)\b[:,]?", "\n- "),
            (r"(?i)\b(?:finally|lastly)\b[:,]?", "\n- ")
        ]

        if re.search(r"(?i)\b(?:first|number one)\b", text) and re.search(r"(?i)\b(?:second|number two)\b", text):
            list_text = text
            for pat, rep in ordinals:
                list_text = re.sub(pat, rep, list_text)
            list_text = re.sub(r"\n\s*\n", "\n", list_text).strip()
            return list_text, True

        return text, False

    def _apply_concise(self, text: str) -> Tuple[str, bool]:
        original = text
        for pat, rep in CONCISE_MAP.items():
            text = re.sub(pat, rep, text, flags=re.IGNORECASE)
        return text, (text != original)

    def _format_email(self, text: str) -> Tuple[str, bool]:
        original = text
        greeting_match = re.match(r"(?i)^(hi|hello|dear|hey)\s+([a-zA-Z]+)[,\s]*(.*)", text)
        if greeting_match:
            greet, name, body = greeting_match.groups()
            text = f"{greet.capitalize()} {name.capitalize()},\n\n{body.strip()}"

        signoff_match = re.search(r"(?i)(.*?)[\s,]*(thanks|thank you|best regards|regards|cheers)[\s,]*([a-zA-Z]*)$", text)
        if signoff_match:
            body, signoff, sender = signoff_match.groups()
            sender_str = f"\n{sender.capitalize()}" if sender else ""
            text = f"{body.strip()}\n\n{signoff.capitalize()},{sender_str}".strip()

        return text, (text != original)

    def _apply_professional(self, text: str) -> str:
        lines = text.split("\n")
        res_lines = []
        for line in lines:
            if line:
                sentences = re.split(r"([.?!]\s+)", line)
                capped = []
                for s in sentences:
                    if s and s[0].islower():
                        capped.append(s[0].upper() + s[1:])
                    else:
                        capped.append(s)
                res_lines.append("".join(capped))
            else:
                res_lines.append("")
        return "\n".join(res_lines)

    def _finalize_punctuation(
        self,
        text: str,
        style: str = "professional",
        preceding_text: Optional[str] = None,
        following_text: Optional[str] = None
    ) -> str:
        text = text.strip()
        if not text:
            return ""

        # Remove duplicate punctuation internal to text
        text = re.sub(r"\.{2,}", ".", text)
        text = re.sub(r",{2,}", ",", text)

        # Caret-aware duplicate punctuation: If following text starts with punctuation, strip trailing
        if following_text is not None and following_text.strip():
            f_head = following_text.lstrip()
            if f_head and f_head[0] in (".", ",", "!", "?", ";", ":"):
                text = text.rstrip(".!?,;:")

        # For terminal commands, NEVER append a trailing period or capitalize initial command
        KNOWN_COMMANDS = (
            "git", "npm", "pnpm", "yarn", "pip", "python", "pytest", "docker", "kubectl",
            "cd", "ls", "cat", "grep", "curl", "wget", "ssh", "scp", "tar", "zip",
            "cargo", "go", "make", "cmake", "npx", "node", "deno", "bun", "mv", "cp", "rm"
        )
        first_token = text.split()[0] if text.split() else ""
        first_word = first_token.lower()
        is_cli_cmd = first_word in KNOWN_COMMANDS

        is_camel_case = bool(re.match(r"^[a-z]+[A-Z][a-zA-Z0-9]*$", first_token if style in ("developer", "technical", "terminal") else text))
        is_snake_case = bool(re.match(r"^[a-z0-9]+(?:_[a-z0-9]+)+$", first_token if style in ("developer", "technical", "terminal") else text))
        is_scoped_symbol = style in ("developer", "technical", "terminal") and "::" in first_token

        is_mid_sentence = False
        if preceding_text is not None and preceding_text.strip():
            p_tail = preceding_text.rstrip()
            if p_tail and p_tail[-1] not in (".", "!", "?", ":", "\n", "\r"):
                is_mid_sentence = True
            # A list item or table cell starts a new sentence: "- ", "* ", "• ", "> ",
            # "# " or "1) " alone on its line, or a cell after "|".
            last_line = preceding_text.splitlines()[-1] if preceding_text.splitlines() else ""
            if re.fullmatch(r"\s*(?:[-*\u2022>#]+|\d+[.)])\s*", last_line) or p_tail.endswith("|"):
                is_mid_sentence = False

        if style != "terminal" and not is_cli_cmd and not is_camel_case and not is_snake_case and not is_scoped_symbol:
            if is_mid_sentence:
                # Caret-aware formatting: Mid-sentence insertion suppresses initial capitalization
                # except for canonical acronyms and single 'I'
                words = text.split(maxsplit=1)
                has_internal_caps = bool(words and any(ch.isupper() for ch in words[0][1:]))
                if (
                    words
                    and not has_internal_caps
                    and words[0] != "I"
                    and words[0].lower() not in ("api", "json", "sql", "http", "https")
                ):
                    text = text[0].lower() + text[1:]
            else:
                # Capitalize start if alphabetic
                if text and text[0].islower():
                    text = text[0].upper() + text[1:]

        if style == "terminal":
            # Under no circumstances should terminal profile add trailing punctuation
            return text

        # For developer code, URLs, and commands, do NOT append trailing period
        is_code_or_url = (
            style in ("developer", "technical", "terminal") or
            is_cli_cmd or
            re.match(r"^(?:https?://|www\.|git\s+|docker\s+|npm\s+|pip\s+|cd\s+|curl\s+)", text, re.IGNORECASE) or
            re.search(r"^[a-zA-Z0-9_\-\.]+\([a-zA-Z0-9_,\s]*\)$", text) or
            re.match(r"^[a-z]+[A-Z][a-zA-Z0-9]*$", text) or
            re.match(r"^[a-z0-9]+(?:_[a-z0-9]+)+$", text)
        )

        # Terminal punctuation check supporting Latin, CJK, Indic, and Arabic marks
        terminal_marks = (
            ".", "!", "?", ":", ";", "-", "…",
            "。", "！", "？", "：", "；",  # CJK
            "।", "॥",                     # Devanagari / Indic
            "؟", "؛", "ـ"                  # Arabic
        )
        has_following_punct = False
        is_mid_sentence_following = False
        if following_text is not None and following_text.strip():
            f_head = following_text.lstrip()
            if f_head and f_head[0] in (".", ",", "!", "?", ";", ":"):
                has_following_punct = True
            elif f_head and f_head[0].islower():
                is_mid_sentence_following = True

        if not is_code_or_url and "\n" not in text and not has_following_punct and not is_mid_sentence_following and not text.endswith(terminal_marks):
            text += "."
        elif has_following_punct:
            text = text.rstrip(".!?,;:")

        return text



class AutomaticCorrectionDetector:
    """
    Automatic Dictionary Learning Watcher (FluidVoice Parity).
    Observes text modifications following an injection. When a user manually
    corrects a mistranscribed word >= 2 times within 7 days, this detector
    surfaces the pair as a recommended dictionary addition.
    """
    def __init__(self, required_occurrences: int = 2, window_days: int = 7, storage_path: Optional[str] = None):
        import threading
        import time
        self.required_occurrences = required_occurrences
        self.window_sec = window_days * 86400
        self._history: Dict[str, Dict[str, Any]] = {}
        self._recent_injections: List[Dict[str, Any]] = []
        self._lock = threading.RLock()

        # Disk persistence path: configured dir or ~/.flowpilot/corrections.json
        if storage_path:
            self._storage_path = storage_path
        else:
            cfg_dir = os.environ.get("FLOWPILOT_CONFIG_DIR", os.path.join(os.path.expanduser("~"), ".flowpilot"))
            self._storage_path = os.path.join(cfg_dir, "corrections.json")

        self._load_from_disk()

    def _load_from_disk(self) -> None:
        """Loads correction history from JSON file on disk."""
        if not self._storage_path or not os.path.exists(self._storage_path):
            return
        try:
            import json
            with open(self._storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                with self._lock:
                    self._history = data
        except Exception:
            pass

    def _save_to_disk(self) -> None:
        """Atomically saves correction history to JSON file on disk."""
        if not self._storage_path:
            return
        try:
            import json
            folder = os.path.dirname(os.path.abspath(self._storage_path))
            os.makedirs(folder, exist_ok=True)
            temp_path = self._storage_path + ".tmp"
            with self._lock:
                to_save = dict(self._history)
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(to_save, f, indent=2)
            if os.path.exists(self._storage_path):
                os.replace(temp_path, self._storage_path)
            else:
                os.rename(temp_path, self._storage_path)
        except Exception:
            pass

    def clear(self) -> None:
        """Clears all in-memory history and updates disk."""
        with self._lock:
            self._history.clear()
            self._recent_injections.clear()
        self._save_to_disk()

    def record_injection(self, text: str, hwnd: Optional[int] = None, timestamp: Optional[float] = None) -> None:
        """Stores recent injection for diffing against subsequent user corrections."""
        import time
        now = timestamp if timestamp is not None else time.time()
        with self._lock:
            self._recent_injections.append({
                "text": text,
                "hwnd": hwnd,
                "timestamp": now
            })
            cutoff = now - 300.0
            self._recent_injections = [inj for inj in self._recent_injections if inj["timestamp"] >= cutoff][-20:]

    def inspect_buffer_change(self, new_buffer: str, hwnd: Optional[int] = None, timestamp: Optional[float] = None) -> Optional[Tuple[str, str]]:
        """
        Detects if a recent injection in this hwnd was manually edited by the user.
        Uses longest-common-prefix and longest-common-suffix to extract the replaced span.
        """
        import time
        now = timestamp if timestamp is not None else time.time()
        with self._lock:
            candidate_inj = None
            for inj in reversed(self._recent_injections):
                if (hwnd is None or inj["hwnd"] == hwnd) and (now - inj["timestamp"] <= 30.0):
                    candidate_inj = inj
                    break

            if not candidate_inj:
                return None

            orig_text = candidate_inj["text"]
            if orig_text == new_buffer or not orig_text or not new_buffer:
                return None

            pair = self.extract_diff_pair(orig_text, new_buffer)
            if pair:
                heard, corrected = pair
                self.record_occurrence(heard, corrected, timestamp=now)
                return pair
            return None

    @classmethod
    def extract_diff_pair(cls, before: str, after: str) -> Optional[Tuple[str, str]]:
        """Extracts (heard, corrected) token pair using common prefix and suffix diffing."""
        if before == after:
            return None

        p = 0
        min_len = min(len(before), len(after))
        while p < min_len and before[p] == after[p]:
            p += 1

        s = 0
        while s < (min_len - p) and before[len(before) - 1 - s] == after[len(after) - 1 - s]:
            s += 1

        # Expand outwards to whole token/word boundaries so partial matches (e.g. 'K' in K8s / Kubernetes)
        # expand to the full words rather than sub-word fragments ('8', 'ubernete').
        while p > 0 and before[p - 1].isalnum() and after[p - 1].isalnum():
            p -= 1

        while s > 0 and (len(before) - s < len(before)) and (len(after) - s < len(after)) and before[len(before) - s].isalnum() and after[len(after) - s].isalnum():
            s -= 1

        diff_before = before[p:len(before) - s].strip(" ,.!?;:\"'()[]{}")
        diff_after = after[p:len(after) - s].strip(" ,.!?;:\"'()[]{}")

        if not diff_before or not diff_after or diff_before == diff_after:
            return None
        if len(diff_before.split()) > 3 or len(diff_after.split()) > 3:
            return None
        if len(diff_before) > 40 or len(diff_after) > 40:
            return None

        return (diff_before, diff_after)

    def record_occurrence(self, heard: str, corrected: str, timestamp: Optional[float] = None) -> None:
        import time
        now = timestamp if timestamp is not None else time.time()
        key = f"{heard.strip().lower()}->{corrected.strip().lower()}"
        with self._lock:
            if key not in self._history:
                self._history[key] = {
                    "heard": heard.strip(),
                    "corrected": corrected.strip(),
                    "timestamps": [],
                    "dismissed_until": 0.0
                }
            entry = self._history[key]
            entry["timestamps"] = [t for t in entry["timestamps"] if now - t <= self.window_sec]
            entry["timestamps"].append(now)
        self._save_to_disk()

    def get_pending_suggestions(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        import time
        current_time = now if now is not None else time.time()
        suggestions = []
        with self._lock:
            for key, entry in self._history.items():
                if entry["dismissed_until"] > current_time:
                    continue
                valid_ts = [t for t in entry["timestamps"] if current_time - t <= self.window_sec]
                if len(valid_ts) >= self.required_occurrences:
                    suggestions.append({
                        "heard": entry["heard"],
                        "corrected": entry["corrected"],
                        "occurrences": len(valid_ts),
                        "last_seen": max(valid_ts)
                    })
        return suggestions

    def dismiss_suggestion(self, heard: str, corrected: str, cooldown_days: int = 7, now: Optional[float] = None) -> None:
        import time
        current_time = now if now is not None else time.time()
        key = f"{heard.strip().lower()}->{corrected.strip().lower()}"
        with self._lock:
            if key in self._history:
                self._history[key]["dismissed_until"] = current_time + (cooldown_days * 86400)
        self._save_to_disk()


_shared_correction_detector: Optional[AutomaticCorrectionDetector] = None
_detector_lock = threading.Lock()

def get_correction_detector(storage_path: Optional[str] = None) -> AutomaticCorrectionDetector:
    global _shared_correction_detector
    with _detector_lock:
        if _shared_correction_detector is None:
            _shared_correction_detector = AutomaticCorrectionDetector(storage_path=storage_path)
        return _shared_correction_detector
