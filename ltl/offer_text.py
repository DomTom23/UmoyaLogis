"""Informacje z wolnego opisu oferty: wymiary ładunku (LDM, ponadgabaryt) i żądanie wpłaty od przewoźnika.

Zapisy wymiarów, które trzeba odróżnić:

* ``4 pal 120x80x140``, ``2 x 150x150x80`` - **liczba sztuk** (słowo „pal/szt/colli” albo cztery liczby), dalej wymiary jednej sztuki,
* ``4 x 120x80`` - trzy liczby, z których pierwsza to mała liczba sztuk, a dwie pozostałe to podstawa palety w cm,
* ``1200x800x493 mm`` - milimetry (bez jednostki też, gdy w centymetrach podstawa byłaby szersza niż 4 m),
* ``148 x 114 x 84 cm``, ``800x290x310cm``, ``5x2,7x2,9`` - **długość x szerokość x wysokość jednej sztuki** (dawniej czytane jako 148 sztuk 114x84, więc paczka
  241 kg zajmowała całą naczepę).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# granice tego, co wejdzie na zwykłą naczepę (firanka / mega) bez zezwoleń na ponadgabaryt
MAX_WIDTH_M = 2.55
MAX_HEIGHT_M = 3.0
MAX_LENGTH_M = 13.6

_NUM = r"\d+(?:[.,]\d+)?"
_SEP = r"\s*[x*×X]\s*"
_CHAIN = re.compile(
    r"(?<![\d.,])"
    r"(?:(?P<n>\d{1,3})\s*(?:x|×)?\s*(?:pal\w*|pall?et\w*|europal\w*|colli|szt\.?|ep\b)\s*[:–—-]?\s*)?"
    rf"(?P<chain>{_NUM}(?:\s*(?:mm|cm|m)?{_SEP}{_NUM}){{1,3}})"
    r"\s*(?P<unit>mm\b|cm\b|m\b)?", re.I)


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def _meters(values: list[float], unit: str) -> list[float]:
    if not unit:                                                  # „6,28 x 0,13” to metry, „700x140x85” to centymetry, „1200x800x493” to milimetry
        unit = "m" if max(values) <= 14 else ("mm" if len(values) > 1 and sorted(values)[-2] > 400 else "cm")
    return [v / {"mm": 1000, "cm": 100, "m": 1}[unit] for v in values]


@dataclass(frozen=True)
class Item:
    count: int
    length: float                       # m: dłuższy bok podstawy
    width: float                        # m: krótszy bok podstawy
    height: Optional[float] = None      # m
    certain: bool = True                # False: sam zapis „AxB” bez liczby sztuk (nie zgadujemy z niego LDM)


def items(text: str) -> list[Item]:
    """Sztuki ładunku z wymiarami zapisanymi jako łańcuch ``AxB[xC[xD]]``."""
    out: list[Item] = []
    for m in _CHAIN.finditer(text or ""):
        values = [_num(v) for v in re.findall(_NUM, m["chain"])]
        inner = re.search(r"\d\s*(mm|cm)\b", m["chain"], re.I)        # „80 cm × 60 cm”: jednostka przy liczbach
        unit = (m["unit"] or (inner[1] if inner else "")).lower()
        count, certain = None, True
        if m["n"]:                                                    # „4 pal 120x80x140”
            count, dims = int(m["n"]), values
        elif len(values) == 4:                                        # „3 x 40x30x23”
            count, dims = int(values[0]), values[1:]
        elif len(values) == 3 and values[0].is_integer() and 1 <= values[0] <= 33 and min(values[1:]) >= 40:
            count, dims = int(values[0]), values[1:]                  # „4 x 120x80”
        elif len(values) == 3:                                        # „148 x 114 x 84”: jedna sztuka
            count, dims = 1, values
        else:                                                         # samo „3x2,85”: podstawa bez liczby sztuk
            count, dims, certain = 1, values, False
        if len(dims) < 2 or not count:
            continue
        metres = _meters(dims[:3], unit)
        a, b = metres[0], metres[1]
        height = metres[2] if len(metres) > 2 else None
        out.append(Item(count, max(a, b), min(a, b), height, certain))
    return out


def ldm_from_dimensions(text: str) -> Optional[float]:
    """LDM z wymiarów w opisie: suma powierzchni podłogi (n x długość x szerokość) / 2,4 m szerokości naczepy."""
    total = 0.0
    for it in items(text):
        if it.certain and 0.2 <= it.length <= MAX_LENGTH_M and 0.2 <= it.width <= 3.0:    # inaczej to nie wymiary ładunku („3 x 400 x 120 kg”)
            total += it.count * it.length * it.width / 2.4
    return round(total, 2) if total > 0 else None


_KEYWORDS = {
    "width": r"szer(?:oko(?:ść|sc))?|width|breite",
    "height": r"wys(?:oko(?:ść|sc))?|height|höhe",
    "length": r"(?:dł|dl)(?:ugo(?:ść|sc))?|length|länge",
}


def _keyword_values(text: str, keyword: str) -> list[float]:
    """Wartości (w metrach) przy słowie „szer/wys/dł”: liczba przyklejona przed słowem („290wys”) ma pierwszeństwo, inaczej liczba po nim („wys 3,3”)."""
    out = []
    for m in re.finditer(rf"(?:(?P<before>{_NUM})(?P<bunit>mm|cm|m)?)?(?<![a-ząćęłńóśźż])(?:{keyword})(?![a-ząćęłńóśźż])\.?\s*:?\s*(?:(?P<after>{_NUM})\s*(?P<aunit>mm\b|cm\b|m\b)?)?",
                         text, re.I):
        value, unit = (m["before"], m["bunit"]) if m["before"] else (m["after"], m["aunit"])
        if value:
            v, unit = _num(value), (unit or "").lower()
            if not unit:
                unit = "m" if v <= 15 else ("mm" if v > 1500 else "cm")
            out.append(v / {"mm": 1000, "cm": 100, "m": 1}[unit])
    return out


def oversize_reason(text: str) -> str:
    """Dlaczego ładunek nie wejdzie na zwykłą naczepę (szerokość, wysokość, długość z opisu), albo pusty tekst."""
    text = str(text or "")
    found = items(text)
    width = max([it.width for it in found if it.certain and it.length <= 25] + _keyword_values(text, _KEYWORDS["width"]), default=0.0)
    height = max([it.height for it in found if it.certain and it.height and it.length <= 25] + _keyword_values(text, _KEYWORDS["height"]), default=0.0)
    length = max([it.length for it in found if it.certain] + _keyword_values(text, _KEYWORDS["length"]), default=0.0)
    why = [f"{name} " + f"{value:g}".replace(".", ",") + " m" for name, value, limit in
           (("szer.", round(width, 2), MAX_WIDTH_M), ("wys.", round(height, 2), MAX_HEIGHT_M), ("dł.", round(length, 2), MAX_LENGTH_M))
           if limit < value <= 40]                        # powyżej 40 m to nie wymiar (np. numer albo milimetry)
    return ", ".join(why)


_DEPOSIT = re.compile(
    r"(?<!bez )\b(?:kaucj\w*|kaution|deposit|anzahlung|vorkasse)\b"
    r"|\b(?:trzeba|należy|nalezy|musi\w*|proszę|prosze)\b[^.,;!?]{0,30}?\b(?:zapłacić|zaplacic|wpłacić|wplacic|opłacić|oplacic)\b", re.I)


def asks_for_payment(text: str) -> bool:
    """Czy zleceniodawca żąda od przewoźnika wpłaty (kaucja, „trzeba zapłacić 1000e”) - typowy znak oszustwa na giełdzie."""
    return bool(_DEPOSIT.search(str(text or "")))


_MULTI_STOP = re.compile(
    r"(?<![\d.,:])(?:[2-9]|dwa|dwóch|dwoch|trzy|trzech)\s*(?:x\s*)?(?:miejsc\w*\s+|punkt\w*\s+)?(?:za|roz)[łl]adun\w*"
    r"|(?<![\d.,:])[2-9]\s*(?:x\s*)?(?:lade|entlade|belade|abladestell)\w*"
    r"|(?<![\d.,:])[2-9]\s*x\s*(?:loading|unloading|delivery|pick[- ]?up)"
    r"|(?:dodatkow\w+|drugi\w*)\s+(?:punkt\w*|za[łl]adun\w*|roz[łl]adun\w*|adres\w*)"
    r"|multi[- ]?(?:drop|stop|pick)|\bzoll\s*stop\b"
    r"|\+\s*(?:za[łl]\w*\.?\s*|roz[łl]\w*\.?\s*|(?:un)?load\w*\s*)?(?:AT|BE|CH|CZ|DE|DK|ES|FR|GB|HU|IT|LU|NL|PL|SK)[\s,-]{0,3}\d{4,5}\b", re.IGNORECASE)
_STOP_RATIO = re.compile(r"(?<![\d:.,/])([1-9]):([1-9])(?![\d:.,/])")          # „2:3” = 2 załadunki i 3 rozładunki („1:1” to zwykłe zlecenie, „12:30” to godzina)


def extra_stops_mention(text) -> str:
    """Fragment opisu mówiący o więcej niż jednym załadunku / rozładunku (np. „2 rozładunki”), pusty tekst = brak."""
    text = str(text or "")
    m = _MULTI_STOP.search(text)
    if m:
        return m.group(0).strip()
    ratio = next((r for r in _STOP_RATIO.finditer(text) if r.groups() != ("1", "1")), None)
    return ratio.group(0) if ratio else ""
