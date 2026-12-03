"""Languages offered in the UI.

`streaming` marks languages Amazon Transcribe supports for streaming. AWS adds
languages regularly; if one is missing here, add it — the API is the source of
truth and any unsupported combination comes back as a clear AWS error in the UI.
"""

LANGUAGES = [
    ("en-US", "English (US)", True),
    ("en-GB", "English (UK)", True),
    ("en-AU", "English (Australia)", True),
    ("en-IN", "English (India)", True),
    ("en-IE", "English (Ireland)", True),
    ("en-NZ", "English (New Zealand)", True),
    ("en-ZA", "English (South Africa)", True),
    ("en-AB", "English (Scotland)", True),
    ("en-WL", "English (Wales)", True),
    ("es-US", "Spanish (US)", True),
    ("es-ES", "Spanish (Spain)", True),
    ("fr-FR", "French (France)", True),
    ("fr-CA", "French (Canada)", True),
    ("de-DE", "German", True),
    ("de-CH", "German (Switzerland)", True),
    ("it-IT", "Italian", True),
    ("pt-BR", "Portuguese (Brazil)", True),
    ("pt-PT", "Portuguese (Portugal)", True),
    ("nl-NL", "Dutch", True),
    ("sv-SE", "Swedish", True),
    ("da-DK", "Danish", True),
    ("no-NO", "Norwegian", True),
    ("fi-FI", "Finnish", True),
    ("pl-PL", "Polish", True),
    ("ru-RU", "Russian", True),
    ("uk-UA", "Ukrainian", True),
    ("tr-TR", "Turkish", True),
    ("el-GR", "Greek", True),
    ("cs-CZ", "Czech", True),
    ("sk-SK", "Slovak", True),
    ("ro-RO", "Romanian", True),
    ("hu-HU", "Hungarian", True),
    ("he-IL", "Hebrew", True),
    ("ar-SA", "Arabic (Saudi Arabia)", True),
    ("ar-AE", "Arabic (Gulf)", True),
    ("fa-IR", "Persian", True),
    ("hi-IN", "Hindi", True),
    ("ta-IN", "Tamil", True),
    ("te-IN", "Telugu", True),
    ("bn-IN", "Bengali", False),
    ("ur-PK", "Urdu", False),
    ("ja-JP", "Japanese", True),
    ("ko-KR", "Korean", True),
    ("zh-CN", "Chinese (Mandarin, Simplified)", True),
    ("zh-TW", "Chinese (Mandarin, Traditional)", True),
    ("zh-HK", "Chinese (Cantonese)", True),
    ("th-TH", "Thai", True),
    ("vi-VN", "Vietnamese", True),
    ("id-ID", "Indonesian", True),
    ("ms-MY", "Malay", True),
    ("tl-PH", "Tagalog", True),
    ("sw-KE", "Swahili (Kenya)", True),
    ("af-ZA", "Afrikaans", True),
]

# Languages the product needs. First of each language is the default for auto-detect
# (AWS allows only one variant per language in a single auto-detect request).
PRODUCT_LANGUAGES = [
    "en-US", "en-GB", "fr-FR", "fr-CA", "de-DE", "it-IT", "cs-CZ", "hu-HU", "nl-NL", "sv-SE",
    "sk-SK", "es-ES", "pl-PL", "da-DK", "fi-FI", "pt-PT",
]

# PII entity types Amazon Transcribe can identify/redact.
PII_TYPES = [
    "NAME", "ADDRESS", "EMAIL", "PHONE", "SSN", "PIN",
    "CREDIT_DEBIT_NUMBER", "CREDIT_DEBIT_CVV", "CREDIT_DEBIT_EXPIRY",
    "BANK_ACCOUNT_NUMBER", "BANK_ROUTING",
]


def as_json():
    return [{"code": c, "name": n, "streaming": s} for c, n, s in LANGUAGES]
