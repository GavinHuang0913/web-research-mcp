from __future__ import annotations

import io
import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any, Callable

import fitz
import pdfplumber
from pypdf import PdfReader


CONTROL_CHAR_RE = re.compile(
    r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]"
)

WHITESPACE_RE = re.compile(r"[ \t]+")
MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

COMMON_CJK_PUNCTUATION = set(
    "，。；：！？、（）「」『』《》〈〉【】％年月日億元萬千股"
)

# ---
EXPECTED_SCRIPT_NAMES = {
    "LATIN",
    "CJK",
    "HIRAGANA",
    "KATAKANA",
    "HANGUL",
    "BOPOMOFO",
}

SUSPICIOUS_SCRIPT_NAMES = {
    "ARABIC",
    "ARMENIAN",
    "BENGALI",
    "CANADIAN",
    "CHEROKEE",
    "CYRILLIC",
    "DEVANAGARI",
    "ETHIOPIC",
    "GEORGIAN",
    "GUJARATI",
    "GURMUKHI",
    "HEBREW",
    "KANNADA",
    "KHMER",
    "LAO",
    "MALAYALAM",
    "MYANMAR",
    "ORIYA",
    "SINHALA",
    "TAMIL",
    "TELUGU",
    "THAANA",
    "THAI",
    "TIBETAN",
}

GARBLED_TOKEN_PATTERNS = (
    re.compile(r"\bFF\d{2,5}\b", re.IGNORECASE),
    re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f]"),
    re.compile(r"[\uFFF0-\uFFFF]"),
    re.compile(r"[\uE000-\uF8FF]"),
)

NORMAL_WORD_RE = re.compile(
    r"[A-Za-z]{2,}"
    r"|[0-9]{1,4}(?:[,.][0-9]{1,3})*"
    r"|[\u3400-\u9FFF]{1,}"
)

SUSPICIOUS_SYMBOL_RANGES = (
    (0x2190, 0x2BFF),
    (0x1D100, 0x1D1FF),
)

# ---
EXPECTED_SCRIPT_NAMES = {
    "LATIN",
    "CJK",
    "HIRAGANA",
    "KATAKANA",
    "HANGUL",
    "BOPOMOFO",
}

SUSPICIOUS_SCRIPT_NAMES = {
    "ARABIC",
    "ARMENIAN",
    "BENGALI",
    "CANADIAN",
    "CHEROKEE",
    "CYRILLIC",
    "DEVANAGARI",
    "ETHIOPIC",
    "GEORGIAN",
    "GUJARATI",
    "GURMUKHI",
    "HEBREW",
    "KANNADA",
    "KHMER",
    "LAO",
    "MALAYALAM",
    "MYANMAR",
    "ORIYA",
    "SINHALA",
    "TAMIL",
    "TELUGU",
    "THAANA",
    "THAI",
    "TIBETAN",
}

GARBLED_TOKEN_PATTERNS = (
    re.compile(r"\bFF\d{2,5}\b", re.IGNORECASE),
    re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f]"),
    re.compile(r"[\uFFF0-\uFFFF]"),
    re.compile(r"[\uE000-\uF8FF]"),
)

NORMAL_WORD_RE = re.compile(
    r"[A-Za-z]{2,}"
    r"|[0-9]{1,4}(?:[,.][0-9]{1,3})*"
    r"|[\u3400-\u9FFF]{1,}"
)

SUSPICIOUS_SYMBOL_RANGES = (
    (0x2190, 0x2BFF),
    (0x1D100, 0x1D1FF),
)


@dataclass
class PageText:
    page: int
    text: str
    text_length: int
    quality_score: float
    status: str = "ok"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParserAttempt:
    parser: str
    status: str
    quality_score: float
    quality_metrics: dict[str, float]
    text_length: int
    total_pages: int
    processed_pages: int
    pages: list[dict[str, Any]]
    text: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def clean_text(value: str | None) -> str:
    if not value:
        return ""

    value = value.replace("\u00a0", " ")
    value = value.replace("\r\n", "\n")
    value = value.replace("\r", "\n")
    value = CONTROL_CHAR_RE.sub("", value)

    lines: list[str] = []

    for raw_line in value.splitlines():
        line = WHITESPACE_RE.sub(" ", raw_line).strip()

        if line:
            lines.append(line)

    value = "\n".join(lines)
    value = MULTI_NEWLINE_RE.sub("\n\n", value)

    return value.strip()


def is_cjk_character(char: str) -> bool:
    if not char:
        return False

    codepoint = ord(char)

    return (
        0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or 0xF900 <= codepoint <= 0xFAFF
        or 0x3040 <= codepoint <= 0x30FF
        or 0xAC00 <= codepoint <= 0xD7AF
    )

def get_unicode_script_name(char: str) -> str:
    if not char:
        return "UNKNOWN"

    if is_cjk_character(char):
        return "CJK"

    codepoint = ord(char)

    if 0x3040 <= codepoint <= 0x309F:
        return "HIRAGANA"

    if 0x30A0 <= codepoint <= 0x30FF:
        return "KATAKANA"

    if 0xAC00 <= codepoint <= 0xD7AF:
        return "HANGUL"

    if 0x3100 <= codepoint <= 0x312F:
        return "BOPOMOFO"

    try:
        name = unicodedata.name(char)
    except ValueError:
        return "UNKNOWN"

    return name.split(" ", 1)[0]


def is_suspicious_symbol(char: str) -> bool:
    if not char:
        return False

    codepoint = ord(char)

    for start, end in SUSPICIOUS_SYMBOL_RANGES:
        if start <= codepoint <= end:
            return True

    category = unicodedata.category(char)

    return category in {
        "Co",  # Private use
        "Cs",  # Surrogate
        "Cn",  # Unassigned
    }


def count_garbled_tokens(text: str) -> int:
    count = 0

    for pattern in GARBLED_TOKEN_PATTERNS:
        count += len(pattern.findall(text))

    return count

def analyze_text_structure(
    text: str,
) -> dict[str, float]:
    cleaned = clean_text(text)

    if not cleaned:
        return {
            "expected_script_ratio": 0.0,
            "suspicious_script_ratio": 0.0,
            "suspicious_symbol_ratio": 0.0,
            "normal_token_ratio": 0.0,
            "garbled_token_ratio": 0.0,
            "script_diversity": 0.0,
        }

    meaningful_chars = [
        char
        for char in cleaned
        if not char.isspace()
    ]

    total = max(len(meaningful_chars), 1)

    expected_count = 0
    suspicious_script_count = 0
    suspicious_symbol_count = 0
    scripts: set[str] = set()

    for char in meaningful_chars:
        script = get_unicode_script_name(char)

        if char.isalpha() or is_cjk_character(char):
            scripts.add(script)

        if (
            script in EXPECTED_SCRIPT_NAMES
            or char.isdigit()
            or char in COMMON_CJK_PUNCTUATION
        ):
            expected_count += 1

        if script in SUSPICIOUS_SCRIPT_NAMES:
            suspicious_script_count += 1

        if is_suspicious_symbol(char):
            suspicious_symbol_count += 1

    normal_tokens = NORMAL_WORD_RE.findall(cleaned)
    normal_token_chars = sum(
        len(token)
        for token in normal_tokens
    )

    garbled_token_count = count_garbled_tokens(
        text
    )

    expected_script_ratio = expected_count / total
    suspicious_script_ratio = (
        suspicious_script_count / total
    )
    suspicious_symbol_ratio = (
        suspicious_symbol_count / total
    )
    normal_token_ratio = min(
        1.0,
        normal_token_chars / total,
    )
    garbled_token_ratio = min(
        1.0,
        garbled_token_count
        / max(len(normal_tokens), 1),
    )

    script_diversity = min(
        1.0,
        max(len(scripts) - 2, 0) / 6.0,
    )

    return {
        "expected_script_ratio": round(
            expected_script_ratio,
            4,
        ),
        "suspicious_script_ratio": round(
            suspicious_script_ratio,
            4,
        ),
        "suspicious_symbol_ratio": round(
            suspicious_symbol_ratio,
            4,
        ),
        "normal_token_ratio": round(
            normal_token_ratio,
            4,
        ),
        "garbled_token_ratio": round(
            garbled_token_ratio,
            4,
        ),
        "script_diversity": round(
            script_diversity,
            4,
        ),
    }


def is_readable_character(char: str) -> bool:
    if char.isspace():
        return True

    if char.isalnum():
        return True

    if is_cjk_character(char):
        return True

    if char in COMMON_CJK_PUNCTUATION:
        return True

    category = unicodedata.category(char)

    return category.startswith(("P", "S"))

def calculate_text_quality(
    text: str | None,
) -> dict[str, float]:
    original = text or ""
    cleaned = clean_text(original)

    if not cleaned:
        return {
            "quality_score": 0.0,
            "readable_ratio": 0.0,
            "cjk_ratio": 0.0,
            "control_ratio": 0.0,
            "replacement_ratio": 0.0,
            "token_ratio": 0.0,
            "expected_script_ratio": 0.0,
            "suspicious_script_ratio": 0.0,
            "suspicious_symbol_ratio": 0.0,
            "normal_token_ratio": 0.0,
            "garbled_token_ratio": 0.0,
            "script_diversity": 0.0,
        }

    total = len(cleaned)

    readable_count = sum(
        1
        for char in cleaned
        if (
            char.isspace()
            or char.isalnum()
            or is_cjk_character(char)
            or char in COMMON_CJK_PUNCTUATION
        )
    )

    cjk_count = sum(
        1
        for char in cleaned
        if is_cjk_character(char)
    )

    control_count = sum(
        1
        for char in original
        if unicodedata.category(char) == "Cc"
        and char not in "\n\r\t"
    )

    replacement_count = cleaned.count("\ufffd")

    words = NORMAL_WORD_RE.findall(cleaned)

    token_chars = sum(
        len(word)
        for word in words
    )

    readable_ratio = readable_count / total
    cjk_ratio = cjk_count / total
    control_ratio = (
        control_count / max(len(original), 1)
    )
    replacement_ratio = (
        replacement_count / total
    )
    token_ratio = min(
        1.0,
        token_chars / max(total, 1),
    )

    structure = analyze_text_structure(
        original
    )

    base_score = (
        readable_ratio * 0.20
        + token_ratio * 0.20
        + structure[
            "expected_script_ratio"
        ] * 0.30
        + structure[
            "normal_token_ratio"
        ] * 0.30
    )

    penalty = (
        min(control_ratio * 12.0, 1.0)
        * 0.35
        + min(replacement_ratio * 12.0, 1.0)
        * 0.40
        + min(
            structure[
                "suspicious_script_ratio"
            ] * 4.0,
            1.0,
        )
        * 0.45
        + min(
            structure[
                "suspicious_symbol_ratio"
            ] * 5.0,
            1.0,
        )
        * 0.35
        + structure[
            "garbled_token_ratio"
        ]
        * 0.25
        + structure[
            "script_diversity"
        ]
        * 0.25
    )

    score = base_score - penalty

    # 有大量正常 CJK 或英文單詞時，給予小幅補償。
    if (
        cjk_ratio >= 0.20
        and structure[
            "suspicious_script_ratio"
        ] < 0.05
    ):
        score += 0.10

    if (
        structure["normal_token_ratio"] >= 0.65
        and structure[
            "suspicious_script_ratio"
        ] < 0.03
    ):
        score += 0.08

    # 極短文字不應獲得太高分。
    length_factor = min(
        1.0,
        math.log10(total + 1) / 2.5,
    )

    score *= length_factor
    score = max(0.0, min(1.0, score))

    return {
        "quality_score": round(score, 4),
        "readable_ratio": round(
            readable_ratio,
            4,
        ),
        "cjk_ratio": round(cjk_ratio, 4),
        "control_ratio": round(
            control_ratio,
            4,
        ),
        "replacement_ratio": round(
            replacement_ratio,
            4,
        ),
        "token_ratio": round(
            token_ratio,
            4,
        ),
        **structure,
    }
#def calculate_text_quality(text: str | None) -> dict[str, float]:
#    cleaned = clean_text(text)

#    if not cleaned:
#        return {
#            "quality_score": 0.0,
#            "readable_ratio": 0.0,
#            "cjk_ratio": 0.0,
#            "control_ratio": 0.0,
#            "replacement_ratio": 0.0,
#            "token_ratio": 0.0,
#        }

#    total = len(cleaned)

#    readable_count = sum(
#        1
#        for char in cleaned
#        if is_readable_character(char)
#    )

#    cjk_count = sum(
#        1
#        for char in cleaned
#        if is_cjk_character(char)
#    )

#    control_count = sum(
#        1
#        for char in text or ""
#        if unicodedata.category(char) == "Cc"
#        and char not in "\n\r\t"
#    )

#    replacement_count = cleaned.count("\ufffd")

#    words = re.findall(
#        r"[A-Za-z0-9]+|[\u3400-\u9FFF]",
#        cleaned,
#    )

#    token_ratio = min(
#        1.0,
#        len(words) / max(total / 4.0, 1.0),
#    )
#    readable_ratio = readable_count / total
#    cjk_ratio = cjk_count / total
#    control_ratio = control_count / max(len(text or ""), 1)
#    replacement_ratio = replacement_count / total

#    score = (
#        readable_ratio * 0.55
#        + token_ratio * 0.25
#        + min(cjk_ratio * 3.0, 1.0) * 0.20
#        - min(control_ratio * 4.0, 1.0) * 0.35
#        - min(replacement_ratio * 10.0, 1.0) * 0.40
#    )

#    # 極短文字不可給太高分。
#    length_factor = min(
#        1.0,
#        math.log10(total + 1) / 3.0,
#    )

#    score *= length_factor
#    score = max(0.0, min(1.0, score))

#    return {
#        "quality_score": round(score, 4),
#        "readable_ratio": round(readable_ratio, 4),
#        "cjk_ratio": round(cjk_ratio, 4),
#        "control_ratio": round(control_ratio, 4),
#        "replacement_ratio": round(
#            replacement_ratio,
#            4,
#        ),
#        "token_ratio": round(token_ratio, 4),
#    }


def build_attempt(
    *,
    parser: str,
    pages: list[PageText],
    total_pages: int,
    error: str | None = None,
) -> ParserAttempt:
    full_text = "\n\n".join(
        page.text
        for page in pages
        if page.text
    )

    metrics = calculate_text_quality(full_text)

    if error and not full_text:
        status = "error"
    elif not full_text:
        status = "empty"
    elif metrics["quality_score"] < 0.35:
        status = "low_quality"
    else:
        status = "ok"

    return ParserAttempt(
        parser=parser,
        status=status,
        quality_score=metrics["quality_score"],
        quality_metrics=metrics,
        text_length=len(full_text),
        total_pages=total_pages,
        processed_pages=len(pages),
        pages=[
            page.to_dict()
            for page in pages
        ],
        text=full_text,
        error=error,
    )


def parse_with_pymupdf(
    content: bytes,
    *,
    max_pages: int,
    max_chars_per_page: int,
) -> ParserAttempt:
    pages: list[PageText] = []

    try:
        document = fitz.open(
            stream=content,
            filetype="pdf",
        )

        total_pages = document.page_count
        processed_pages = min(
            total_pages,
            max_pages,
        )

        for index in range(processed_pages):
            try:
                page = document.load_page(index)

                text = clean_text(
                    page.get_text(
                        "text",
                        sort=True,
                    )
                )

                text = text[:max_chars_per_page]
                metrics = calculate_text_quality(text)

                pages.append(
                    PageText(
                        page=index + 1,
                        text=text,
                        text_length=len(text),
                        quality_score=metrics[
                            "quality_score"
                        ],
                    )
                )

            except Exception as exc:
                pages.append(
                    PageText(
                        page=index + 1,
                        text="",
                        text_length=0,
                        quality_score=0.0,
                        status="extract_error",
                        error=str(exc),
                    )
                )

        document.close()

        return build_attempt(
            parser="pymupdf",
            pages=pages,
            total_pages=total_pages,
        )

    except Exception as exc:
        return build_attempt(
            parser="pymupdf",
            pages=[],
            total_pages=0,
            error=str(exc),
        )


def parse_with_pdfplumber(
    content: bytes,
    *,
    max_pages: int,
    max_chars_per_page: int,
) -> ParserAttempt:
    pages: list[PageText] = []

    try:
        with pdfplumber.open(
            io.BytesIO(content)
        ) as document:
            total_pages = len(document.pages)

            processed_pages = min(
                total_pages,
                max_pages,
            )

            for index in range(processed_pages):
                try:
                    page = document.pages[index]

                    text = clean_text(
                        page.extract_text(
                            x_tolerance=2,
                            y_tolerance=3,
                            layout=False,
                        )
                    )

                    text = text[:max_chars_per_page]
                    metrics = calculate_text_quality(
                        text
                    )

                    pages.append(
                        PageText(
                            page=index + 1,
                            text=text,
                            text_length=len(text),
                            quality_score=metrics[
                                "quality_score"
                            ],
                        )
                    )

                except Exception as exc:
                    pages.append(
                        PageText(
                            page=index + 1,
                            text="",
                            text_length=0,
                            quality_score=0.0,
                            status="extract_error",
                            error=str(exc),
                        )
                    )

        return build_attempt(
            parser="pdfplumber",
            pages=pages,
            total_pages=total_pages,
        )

    except Exception as exc:
        return build_attempt(
            parser="pdfplumber",
            pages=[],
            total_pages=0,
            error=str(exc),
        )


def parse_with_pypdf(
    content: bytes,
    *,
    max_pages: int,
    max_chars_per_page: int,
) -> ParserAttempt:
    pages: list[PageText] = []

    try:
        reader = PdfReader(
            io.BytesIO(content)
        )

        total_pages = len(reader.pages)
        processed_pages = min(
            total_pages,
            max_pages,
        )

        for index in range(processed_pages):
            try:
                text = clean_text(
                    reader.pages[index].extract_text()
                )

                text = text[:max_chars_per_page]
                metrics = calculate_text_quality(text)

                pages.append(
                    PageText(
                        page=index + 1,
                        text=text,
                        text_length=len(text),
                        quality_score=metrics[
                            "quality_score"
                        ],
                    )
                )

            except Exception as exc:
                pages.append(
                    PageText(
                        page=index + 1,
                        text="",
                        text_length=0,
                        quality_score=0.0,
                        status="extract_error",
                        error=str(exc),
                    )
                )

        return build_attempt(
            parser="pypdf",
            pages=pages,
            total_pages=total_pages,
        )

    except Exception as exc:
        return build_attempt(
            parser="pypdf",
            pages=[],
            total_pages=0,
            error=str(exc),
        )


def choose_best_attempt(
    attempts: list[ParserAttempt],
) -> ParserAttempt:
    if not attempts:
        raise ValueError(
            "No parser attempts supplied"
        )

    parser_priority = {
        "pymupdf": 3,
        "pdfplumber": 2,
        "pypdf": 1,
    }

    return max(
        attempts,
        key=lambda attempt: (
            attempt.quality_score,
            attempt.text_length,
            parser_priority.get(
                attempt.parser,
                0,
            ),
        ),
    )


def parse_pdf_bytes(
    content: bytes,
    *,
    max_pages: int = 100,
    max_chars_per_page: int = 20000,
    quality_threshold: float = 0.50,
) -> dict[str, Any]:
    if not content:
        raise ValueError(
            "PDF content is empty"
        )

    if not content.startswith(b"%PDF-"):
        raise ValueError(
            "Content does not start with PDF header"
        )

    parser_functions: list[
        tuple[
            str,
            Callable[..., ParserAttempt],
        ]
    ] = [
        ("pymupdf", parse_with_pymupdf),
        ("pdfplumber", parse_with_pdfplumber),
        ("pypdf", parse_with_pypdf),
    ]

    attempts: list[ParserAttempt] = []

    for parser_name, parser_function in parser_functions:
        attempt = parser_function(
            content,
            max_pages=max_pages,
            max_chars_per_page=max_chars_per_page,
        )

        attempts.append(attempt)

        # 第一層若已經非常好，不必再浪費時間跑其餘 parser。
        if (
            parser_name == "pymupdf"
            and attempt.quality_score >= 0.88
            and attempt.text_length >= 500
        ):
            break

    best = choose_best_attempt(attempts)

    limitations: list[str] = []

    if best.text_length == 0:
        status = "no_extractable_text"
        limitations.append(
            "PDF contains no extractable text; "
            "it may be scanned or image-only"
        )

    elif best.quality_score < quality_threshold:
        status = "low_quality_text"
        limitations.append(
            "Extracted PDF text quality is below "
            f"threshold {quality_threshold}"
        )

        limitations.append(
            "OCR or another document source may be required"
        )

    else:
        status = "ok"

    return {
        "status": status,
        "parser": best.parser,
        "quality_score": best.quality_score,
        "quality_metrics": best.quality_metrics,
        "quality_threshold": quality_threshold,
        "total_pages": best.total_pages,
        "processed_pages": best.processed_pages,
        "pages": best.pages,
        "text": best.text,
        "text_length": best.text_length,
        "parser_attempts": [
            {
                "parser": attempt.parser,
                "status": attempt.status,
                "quality_score": (
                    attempt.quality_score
                ),
                "quality_metrics": (
                    attempt.quality_metrics
                 ),
                "text_length": (
                    attempt.text_length
                ),
                "total_pages": (
                    attempt.total_pages
                ),
                "processed_pages": (
                    attempt.processed_pages
                ),
                "error": attempt.error,
            }
            for attempt in attempts
        ],
        "limitations": limitations,
    }
