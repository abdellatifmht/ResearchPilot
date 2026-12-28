"""Language choices shared by agents and the Markdown renderer."""

from typing import NamedTuple


class Language(NamedTuple):
    name: str
    introduction: str
    conclusion: str
    references: str
    warning: str


LANGUAGES = {
    "ar": Language(
        "Arabic",
        "مقدمة",
        "خلاصة",
        "المراجع",
        "تقرير غير موثّق. راجع المعلومات والمصادر.",
    ),
    "de": Language(
        "German",
        "Einleitung",
        "Fazit",
        "Quellen",
        "Ungeprüfter Bericht. Bitte Aussagen und Quellen prüfen.",
    ),
    "en": Language(
        "English",
        "Introduction",
        "Conclusion",
        "References",
        "Unverified report. Review the claims and sources.",
    ),
    "es": Language(
        "Spanish",
        "Introducción",
        "Conclusión",
        "Referencias",
        "Informe sin verificar. Revise las afirmaciones y las fuentes.",
    ),
    "fr": Language(
        "French",
        "Introduction",
        "Conclusion",
        "Références",
        "Rapport non vérifié. Vérifiez les affirmations et les sources.",
    ),
    "it": Language(
        "Italian",
        "Introduzione",
        "Conclusione",
        "Riferimenti",
        "Rapporto non verificato. Controlla le affermazioni e le fonti.",
    ),
    "ja": Language(
        "Japanese",
        "はじめに",
        "結論",
        "参考文献",
        "未検証のレポートです。記述と出典を確認してください。",
    ),
    "ko": Language(
        "Korean",
        "서론",
        "결론",
        "참고 문헌",
        "검증되지 않은 보고서입니다. 내용과 출처를 확인하세요.",
    ),
    "nl": Language(
        "Dutch",
        "Inleiding",
        "Conclusie",
        "Bronnen",
        "Ongeverifieerd rapport. Controleer de beweringen en bronnen.",
    ),
    "pl": Language(
        "Polish",
        "Wprowadzenie",
        "Wnioski",
        "Źródła",
        "Raport niezweryfikowany. Sprawdź twierdzenia i źródła.",
    ),
    "pt": Language(
        "Portuguese",
        "Introdução",
        "Conclusão",
        "Referências",
        "Relatório não verificado. Confira as afirmações e as fontes.",
    ),
    "ru": Language(
        "Russian",
        "Введение",
        "Заключение",
        "Источники",
        "Отчёт не проверен. Проверьте утверждения и источники.",
    ),
    "tr": Language(
        "Turkish",
        "Giriş",
        "Sonuç",
        "Kaynaklar",
        "Rapor doğrulanmadı. İddiaları ve kaynakları kontrol edin.",
    ),
    "zh": Language(
        "Chinese", "引言", "结论", "参考文献", "报告未经核实。请核对相关陈述及来源。"
    ),
}
SUPPORTED_LANGUAGES = frozenset(LANGUAGES)


def normalize_language(language: str | None) -> str:
    code = (language or "").strip().lower().replace("_", "-").split("-")[0]
    return code if code in LANGUAGES else "en"
