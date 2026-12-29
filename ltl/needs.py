"""Wymagania zapisane w opisie oferty (wolny tekst): ADR, winda, chłodnia, mały pojazd, najazdy, wymiana palet, odprawa celna…

Giełda ma na to osobne pola, ale spedytorzy piszą je w opisie, a czasem zaprzeczają („no ADR”, „bez windy”). Zasady:

* **zaprzeczenie wygrywa** - „No ADR No change” to oferta bez ADR; słowo bez zaprzeczenia w innym miejscu opisu nadal się liczy,
* to, czego zestaw na pewno nie zrobi (ADR bez uprawnień, winda, chłodnia, tylko bus / solówka), jest powodem wykluczenia (``eligibility``),
* reszta to tylko lista dla spedytora (``to_ask``: najazdy, HDS, podwójna obsada, wymiana palet, cło, SENT…) - oferta zostaje w wariantach.

Moduł jest czysty: same wyrażenia regularne, bez interfejsu i bez dostępu do danych."""
from __future__ import annotations

import re
from functools import lru_cache

_I = re.IGNORECASE
# zaprzeczenie tuż przed słowem („no ADR”, „bez konieczności wymiany palet”) albo tuż po nim („ADR: nie”, „winda niepotrzebna”)
_NEG_BEFORE = re.compile(r"(?:\b(?:no|non|not|bez|nie|brak|without|ohne|kein\w*|sans|pas de)\b[\s:/-]*(?:(?:any|konieczności|koniecznosci|potrzeby|wymaga\w*|potrzeb\w*|need(?:ed)?|is|jest|to)\s+){0,2})$", _I)
_NEG_AFTER = re.compile(r"^\s*(?:[:=-]\s*(?:no|nie|nein|non)\b|nie\s*(?:jest\s+)?(?:potrzebn|wymagan|konieczn)\w*|not\s+(?:needed|required|necessary)|free\b)", _I)


def says(text: str, pattern: re.Pattern) -> str:
    """Pierwszy fragment opisu pasujący do wzorca i niezaprzeczony; pusty tekst = brak."""
    for m in pattern.finditer(text or ""):
        if not _NEG_BEFORE.search(text[max(0, m.start() - 40):m.start()]) and not _NEG_AFTER.match(text[m.end():m.end() + 30]):
            return " ".join(m.group(0).split())
    return ""


def denies(text: str, pattern: re.Pattern) -> bool:
    """Opis wspomina o czymś wyłącznie z zaprzeczeniem („no ADR”)."""
    return bool(pattern.search(text or "")) and not says(text, pattern)


ADR = re.compile(r"\badr\b|\bUN[\s-]?\d{4}\b|\bgefahrgut\w*|\bdangerous\s+goods|\b(?:materia[łl]\w*|towar\w*|[łl]adun\w*)\s+niebezpieczn\w*", _I)
# „tail lift”, „tailift”, „taillift”, „tai lift”, „lfit”, winda, Hebebühne, laadklep, hayon
TAIL_LIFT = re.compile(r"\btai?l{0,2}[\s-]*l?ift\w*|\binnolift\b|\b(?:lift|lfit)\b|\bwind[aąęy]\b|\bhebeb(?:ü|ue|u)hne\w*|\bladebordwand\w*|\blaadklep\w*|\bhayon\b", _I)
_TEMP = re.compile(r"\btemp\w*\.?\s*:?\s*(?:od\s+)?[+-]?\s*\d{1,2}\s*(?:°\s*C?|st\.?|C)?\s*(?:-|–|/|÷|do|to|bis)\s*[+-]?\s*\d{1,2}\s*(?:°|st\b|stopni|C\b)"
                   r"|(?<![\d.,])[+-]\s?\d{1,2}\s*(?:-|–|/|÷|do|to|bis)\s*[+-]?\s?\d{1,2}\s*(?:°\s*C?|C\b|st\.?\s*C)"
                   r"|\b(?:temperatur\w*)\s+(?:kontrolowan\w*|controlled)|\btemperature[\s-]+controlled", _I)
_REEFER = re.compile(r"\bch[łl]odni\w*|\breefer\b|\bfrigo\w*|\bk[üu]hl(?:er|fahrzeug|koffer|ware)?\b", _I)
_CURTAIN = re.compile(r"\bfirank\w*|\bplandek\w*|\btaut\w*|\bstandard\w*|\bmega\b|\bcurtain\w*|\bka[żz]d\w*|\bdowoln\w*", _I)
MEGA = re.compile(r"\bmega\b", _I)
_SMALL_ONLY = re.compile(
    r"\b(?:tylko|only|wy[łl][ąa]cznie|nur)\s+(?:na\s+|for\s+|dla\s+)?(?:sol[óo]w?k\w*|solo\b|busa?\b|vana?\b|sprinter\w*|caddy\b|ma[łl]\w+\s+(?:aut|samoch|poj)\w*|small\s+truck\w*)"
    r"|\b(?:solo|sol[óo]w?ka|bus|van)\s+(?:needed\s+)?only\b|\bvan\s+needed\b"
    r"|\b(?:du[żz]\w+|wielk\w+)\s+(?:auto|samoch[óo]d|poj\w+|zestaw|naczepa)\s+nie\s+(?:wjedzie|dojedzie|wje[żz]d[żz]a)"
    r"|\bnaczepa\s+nie\s+(?:wjedzie|dojedzie)|\bno\s+(?:big|large|long)\s+(?:truck|vehicle)s?\b|\bno\s+(?:semi[\s-]?)?trailers?\b", _I)
_NOT_ONLY = re.compile(r"\bor\s+(?:taut\w*|trailer|mega|standard)|\blub\s+(?:naczep\w*|firank\w*|zestaw\w*)", _I)

_PART_LOAD = re.compile(r"\bdo[łl]adun\w*|\bdo[łl]adowa\w*|\bpart[\s-]*la?oa?d\w*|\bltl\b|\bteilladung\w*|\bgroupage\b", _I)
_DIRECT = re.compile(r"\bbezpo[śs]redni\w*|\bdirect(?:ly)?\b|\bdirekt\w*|\bdedykowan\w*|\bdedicated\b", _I)

# pytania dla spedytora: opis -> wzorzec (kolejność = kolejność na liście)
_ASK = (
    ("najazdy", re.compile(r"\bnajazd\w*|\bramps\b", _I)),
    ("HDS / dźwig", re.compile(r"\bhds\b|\bby\s+crane\b|\bd[źz]wig\w*|\bsuwnic\w*|\bkran\b", _I)),
    ("podwójna obsada", re.compile(r"\bpodw[óo]jn\w+\s+obsad\w*|\b(?:2|dw[óo]ch|dwaj|dwoje)\s+kierowc\w*|\b(?:2|two|double)\s+drivers?\b|\bdoppelbesatzung\b", _I)),
    ("wymiana palet", re.compile(r"\bwymian\w*(?:\s+\w+)?\s+palet\w*|\bpalet\w*\s+(?:na|do)\s+wymian\w*|\bpallets?\s+(?:ex)?change\b|\bpalettentausch\b", _I)),
    ("odprawa celna", re.compile(r"\bodpraw\w*|\bc[łl]eni\w*|\bT1\b|\bzoll\w*|\bcustoms?\b|\bagencj\w+\s+celn\w*", _I)),
    ("SENT", re.compile(r"\bSENT\b")),
    ("certyfikat XL", re.compile(r"\bcode\s*xl\b|\bcertyfikat\s+xl\b|\bkod\s+xl\b", _I)),
    ("bez łączenia (transport bezpośredni)", _DIRECT),
)


@lru_cache(maxsize=20_000)
def adr_state(text: str) -> bool | None:
    """True = opis mówi o ADR, False = opis wprost mówi, że ADR nie ma, None = brak informacji."""
    return True if says(text, ADR) else (False if denies(text, ADR) else None)


@lru_cache(maxsize=20_000)
def lift_state(text: str) -> bool | None:
    return True if says(text, TAIL_LIFT) else (False if denies(text, TAIL_LIFT) else None)


@lru_cache(maxsize=20_000)
def cooling_reason(text: str) -> str:
    """Fragment opisu wymagający chłodni (zakres temperatury albo sama chłodnia bez dopuszczenia firanki); pusty tekst = nie wymaga."""
    if temp := says(text, _TEMP):
        return temp
    return "" if _CURTAIN.search(text or "") else says(text, _REEFER)


@lru_cache(maxsize=20_000)
def small_vehicle_reason(text: str) -> str:
    """Fragment opisu mówiący, że ładunek jest tylko dla busa / solówki; pusty tekst = naczepa może być."""
    m = _SMALL_ONLY.search(text or "")
    if not m or _NOT_ONLY.search(text[m.start():m.end() + 40]):
        return ""
    return " ".join(m.group(0).split())


@lru_cache(maxsize=20_000)
def needs_mega(text: str) -> bool:
    """Opis żąda naczepy mega („MEGA”, „Need MEGA”), a nie tylko ją dopuszcza razem ze zwykłą plandeką."""
    return bool(says(text, MEGA)) and not re.search(r"\bstandard\w*|\bplandek\w*|\bfirank\w*|\bka[żz]d\w*|\bdowoln\w*|\bmega\s+ok\b", text or "", _I)


@lru_cache(maxsize=20_000)
def is_part_load(text: str) -> bool:
    """Opis wprost dopuszcza doładunek („DOŁADUNEK”, „part load”, „LTL”, „można doładować”) i nie żąda transportu bezpośredniego."""
    return bool(says(text, _PART_LOAD)) and not says(text, _DIRECT)


@lru_cache(maxsize=20_000)
def to_ask(text: str, extras: str = "") -> str:
    """O co spedytor ma zapytać przed przyjęciem ładunku (lista po przecinku); pusty tekst = opis nie wspomina o niczym szczególnym."""
    both = f"{text or ''} | {extras or ''}"
    return ", ".join(name for name, pattern in _ASK if says(both, pattern))


# ---------------------------------------------------------------- liczba palet -> LDM
_PALLETS = re.compile(
    r"(?<![\d.,:/x*×-])(?P<n>\d{1,2})\s*(?:x\s*)?(?:(?:euro?|std|standard)[\s-]*)?(?:ep\b|epal\b|gb\b|plt\b|pll\b|pal(?:ets?|lets?|etten?)?\b|pall\b|palet\w*|palett\w*|pallet\w*|europal\w*)"
    r"(?!\s*[:–—-]?\s*\d{2,4}\s*[x*×/])", _I)
PALLET_LDM = 0.4                    # europaleta 120 x 80 w poprzek naczepy: 3 sztuki na 1,2 m
MAX_PALLETS = 34


@lru_cache(maxsize=20_000)
def pallets(text: str) -> int:
    """Liczba palet zapisana w opisie bez wymiarów („13 ep”, „8 pal”, „15 pallets”); 0 = brak. Kilka zapisów się sumuje („1 GB + 1 EP”)."""
    n = sum(int(m["n"]) for m in _PALLETS.finditer(text or ""))
    return n if 1 <= n <= MAX_PALLETS else 0
