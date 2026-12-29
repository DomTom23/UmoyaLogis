"""Ustawienia zapisywane jako nazwane „formaty” (np. „Andrzej”, „Ania”) oraz jako ustawienia wspólne.

Każde ustawienie z panelu bocznego ma stały klucz w `st.session_state` (prefiks ``s_``). Format to słownik
klucz -> wartość zapisany w bazie; zmiana ustawienia zapisuje się w aktywnym formacie od razu, a wybór innego formatu
wczytuje jego wartości. Hasła i klucze API nie są zapisywane.

**Ustawienia wspólne** (`GLOBAL_KEYS`: koszty pojazdu, kursy walut i reguły cen szacunkowych) nie należą do żadnego formatu:
są jedne dla wszystkich kont i formatów (`load_global` / `Store.save_global_settings`), bo dotyczą firmy, a nie osoby.
"""
from __future__ import annotations

import re

DEFAULT_FORMAT = "Domyślny"
RULES_KEY = "s_rules"          # reguły cen szacunkowych (lista słowników z edytora tabeli)
COUNTRY_KEY = "s_countries"    # stawki myta i paliwa wg kraju (wspólne): lista {"cc": "DE", "toll": 0.34 | None, "fuel": 1.62 | None}; None = stawka ogólna
MAX_COUNTRIES = 60

# klucz: (wartość domyślna, rodzaj, min, maks)    rodzaj: "num" | "bool" | "text"
SPEC: dict[str, tuple] = {
    "s_fuel": (1.70, "num", 0.5, 4.0), "s_cons": (27.0, "num", 10.0, 60.0), "s_toll": (0.20, "num", 0.0, 1.0),
    "s_day": (300.0, "num", 0.0, 1000.0), "s_speed": (65.0, "num", 40.0, 90.0), "s_pln": (4.25, "num", 3.0, 6.0),
    "s_wph": (0.0, "num", 0.0, 24.0), "s_hand": (2.0, "num", 0.0, 8.0), "s_chan": (0.0, "num", 0.0, 2000.0),
    "s_tun": (0.0, "num", 0.0, 1000.0),
    "s_detour": (300, "num", 0, 1000), "s_gap": (3, "num", 0, 14), "s_maxord": (6, "num", 2, 12),
    "s_topn": (10, "num", 3, 20), "s_ncheck": (20, "num", 10, 40),
    "s_win": (True, "bool"), "s_open": (6, "num", 0, 23), "s_close": (18, "num", 1, 24), "s_tol": (0.0, "num", 0.0, 24.0),
    "s_drest": (11.0, "num", 0.0, 24.0), "s_wrest": (45.0, "num", 0.0, 96.0), "s_idle": (True, "bool"),
    "s_wk_on": (True, "bool"), "s_wk_drive": (9.0, "num", 4.5, 10.0), "s_wk_ext": (2, "num", 0, 2), "s_wk_work": (12.0, "num", 6.0, 13.0),     # zasady czasu pracy kierowcy (ltl/worktime.py)
    "s_wk_short": (0, "num", 0, 3),
    "s_semi": (True, "bool"), "s_adr": (False, "bool"), "s_lift": (False, "bool"), "s_cab": (True, "bool"),
    "s_ftl": (True, "bool"), "s_oversize": (False, "bool"), "s_deposit": (True, "bool"), "s_expired": (True, "bool"),
    "s_dup": (True, "bool"), "s_dpre": (3, "num", 2, 5), "s_dgeo2": (10.0, "num", 0.0, 50.0), "s_dvar": (50.0, "num", 0.0, 100.0), "s_dagg": (True, "bool"), "s_dtwin": (200.0, "num", 0.0, 500.0),      # s_dtwin = identyczny ładunek (waga, LDM, cena, daty) w tym promieniu = duplikat; s_dgeo2 zastąpiło s_dgeo (3 km)
    "s_est": (True, "bool"), "s_avoidch": (True, "bool"),
    "s_sh_on": (True, "bool"), "s_sh_km": (300.0, "num", 0.0, 1000.0), "s_sh_from": (1.0, "num", 0.0, 13.6), "s_sh_split": (4.0, "num", 0.1, 13.6),
    "s_sh_to": (11.9, "num", 0.1, 13.6), "s_sh_p1": (300.0, "num", 0.0, 5000.0), "s_sh_p2": (500.0, "num", 0.0, 5000.0),         # osobne szacowanie krótkich tras
    "s_fxauto": (True, "bool"),                                                      # kursy PLN/GBP/CHF z NBP co 12 godzin (ltl/nbp.py); wyłączone = kursy wpisane ręcznie
    "s_estratio": (2.0, "num", 0.0, 10.0), "s_gbp": (1.16, "num", 0.5, 2.0), "s_chf": (1.07, "num", 0.5, 2.0),            # EUR za 1 GBP / 1 CHF (PLN: s_pln = PLN za 1 EUR)
    "s_minprice": (250.0, "num", 0.0, 5000.0),                                       # oferta z ceną poniżej tej kwoty (EUR) jest wyceniana szacunkiem jak oferta bez ceny; 0 = wyłączone
    "s_tpl": (1.75, "num", 0.0, 5.0), "s_tplwarn": (1.5, "num", 0.0, 5.0),            # 1 LDM = s_tpl ton (LDM = tony / s_tpl; 0 = bez przeliczania); więcej niż s_tplwarn t na LDM = oferta zaznaczona jako ciężka (0 = bez zaznaczania)
    "s_maxldm": (15.6, "num", 1.0, 30.0), "s_maxt": (26.0, "num", 1.0, 60.0),
    "s_stdldm": (13.6, "num", 1.0, 30.0), "s_stdt": (24.0, "num", 1.0, 60.0),         # limity zestawu na naczepie: LDM i tony (w każdym punkcie trasy)
    "s_swapfix": (True, "bool"),                                                      # zamień miejscami wagę i LDM, gdy LDM ponad limit zestawu, a waga mieści się w limicie LDM (np. 24 LDM / 13,6 t z Timocom)
    "s_dlevel": ("Standard", "text"),
    "s_transeu_url": ("", "url"),                                                    # szablon adresu wyszukiwania na Trans.eu (opcjonalny, tylko http/https)                                                # poziom wykrywania duplikatów (DUP_PRESETS) albo „Własny”
    "s_gvw": (40.0, "num", 3.5, 60.0), "s_axle": (11.5, "num", 3.0, 13.0), "s_h": (4.0, "num", 2.0, 4.5),
    "s_w": (2.55, "num", 2.0, 2.6), "s_len": (16.5, "num", 6.0, 18.75), "s_hz": (False, "bool"),
    # ustawienia z zakładki „Dane” i „Start”
    "opt_online": (True, "bool"), "opt_drop": (False, "bool"), "opt_history": (True, "bool"),
    "origin_country": ("PL", "text"), "origin_postal": ("", "text"),
}
# Ustawienia wspólne dla wszystkich kont i formatów (koszty pojazdu, kursy walut; do tego reguły cen szacunkowych: RULES_KEY)
SHORT_KEYS = ("s_sh_on", "s_sh_km", "s_sh_from", "s_sh_split", "s_sh_to", "s_sh_p1", "s_sh_p2")      # osobne szacowanie cen krótkich tras (wspólne jak reguły krajów)
CARGO_KEYS = ("s_tpl", "s_tplwarn", "s_maxldm", "s_maxt", "s_stdldm", "s_stdt", "s_swapfix")      # przelicznik t/LDM, zaznaczanie ciężkich ofert i limity zestawu (wspólne: działają też w Kalkulatorze)
GLOBAL_KEYS = ("s_fuel", "s_cons", "s_toll", "s_day", "s_chan", "s_tun", "s_fxauto", "s_pln", "s_gbp", "s_chf", "s_estratio", "s_minprice",
               "s_transeu_url") + SHORT_KEYS + CARGO_KEYS
FORMAT_KEYS_EXCLUDED = GLOBAL_KEYS

# poziomy wykrywania duplikatów -> (wspólne początkowe znaki kodu, promień punktu na mapie km, zapora w wariancie km, ostre wykrywanie)
DUP_PRESETS = {
    "Łagodny": {"s_dpre": 4, "s_dgeo2": 3.0, "s_dvar": 15.0, "s_dagg": False},
    "Standard": {"s_dpre": 3, "s_dgeo2": 10.0, "s_dvar": 50.0, "s_dagg": True},
    "Mocny": {"s_dpre": 3, "s_dgeo2": 15.0, "s_dvar": 70.0, "s_dagg": True},
}
DUP_LEVELS = list(DUP_PRESETS) + ["Własny"]
DUP_KEYS = ("s_dpre", "s_dgeo2", "s_dvar", "s_dagg")
NCHECK_OPTIONS = (10, 20, 40)           # „Szybko / Standard / Dokładnie” (ile kandydatów sprawdzić na drogach)
PROVIDERS = ["Valhalla - ciężarówka (bez klucza)", "OpenRouteService - HGV (klucz API)", "Brak (linie proste)"]
LISTS = {"s_provider": PROVIDERS}      # wartości z listy (selectbox) - zapisujemy tylko dozwolone
SETTING_KEYS = tuple(SPEC) + ("s_provider", "s_bodies")
FORMAT_KEYS = tuple(k for k in SETTING_KEYS if k not in GLOBAL_KEYS)


def clean_countries(rows) -> list[dict]:
    """Tabela stawek krajów -> bezpieczna lista: kod z 2 liter (duże litery, bez powtórzeń), myto 0-2 EUR/km i paliwo 0,5-4 EUR/l albo None (= stawka ogólna).
    Wiersz bez żadnej stawki jest zachowany (użytkownik jeszcze go uzupełnia)."""
    out, seen = [], set()
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        cc = str(r.get("cc", "")).strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", cc) or cc in seen:
            continue

        def num(key, lo, hi):
            v = r.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                return None
            return float(min(max(v, lo), hi))
        seen.add(cc)
        out.append({"cc": cc, "toll": num("toll", 0.0, 2.0), "fuel": num("fuel", 0.5, 4.0)})
        if len(out) >= MAX_COUNTRIES:
            break
    return out


def defaults(default_bodies: tuple = ()) -> dict:
    d = {k: v[0] for k, v in SPEC.items()}
    d["s_provider"] = PROVIDERS[0]
    d["s_bodies"] = list(default_bodies)
    return d


def sanitize(data: dict | None, default_bodies: tuple = (), all_bodies: tuple = ()) -> dict:
    """Wartości z bazy -> bezpieczne dla widgetów (typ i zakres), brakujące lub błędne = domyślne."""
    out = defaults(default_bodies)
    for k, v in (data or {}).items():
        if k in SPEC:
            default, kind = SPEC[k][0], SPEC[k][1]
            if kind == "bool":
                if isinstance(v, bool):
                    out[k] = v
            elif kind == "text":
                if isinstance(v, str):
                    out[k] = v[:40]
            elif kind == "url":                         # szablon adresu: tylko http(s) (nigdy javascript: itp.), do 500 znaków
                if isinstance(v, str) and (not v.strip() or re.match(r"^https?://\S+$", v.strip())):
                    out[k] = v.strip()[:500]
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                lo, hi = SPEC[k][2], SPEC[k][3]
                v = min(max(v, lo), hi)
                out[k] = int(round(v)) if isinstance(default, int) else float(v)
        elif k == "s_provider" and v in PROVIDERS:
            out[k] = v
        elif k == "s_bodies" and isinstance(v, list):
            out[k] = [b for b in v if not all_bodies or b in all_bodies]
    out["s_ncheck"] = min(NCHECK_OPTIONS, key=lambda x: abs(x - out["s_ncheck"]))
    d = data or {}
    if d.get("s_dlevel") not in DUP_LEVELS:         # starszy format: poziom wynika z zapisanych wartości
        out["s_dlevel"] = next((n for n, p in DUP_PRESETS.items() if all(out[k] == v for k, v in p.items())), "Własny") \
            if any(k in d for k in DUP_KEYS) else "Standard"
    if out["s_dlevel"] in DUP_PRESETS:               # poziom gotowy: wartości szczegółowe zawsze zgodne z nim
        out.update(DUP_PRESETS[out["s_dlevel"]])
    out[COUNTRY_KEY] = clean_countries(d.get(COUNTRY_KEY))
    rules = d.get(RULES_KEY)
    if isinstance(rules, list) and all(isinstance(r, dict) for r in rules):
        from .pricing import migrate_rule_records
        out[RULES_KEY] = migrate_rule_records(rules)
    return out


def global_part(values: dict) -> dict:
    """Z pełnych (sanityzowanych) ustawień zostawia tylko wspólne."""
    out = {k: values[k] for k in GLOBAL_KEYS if k in values}
    if values.get(RULES_KEY) is not None:
        out[RULES_KEY] = values[RULES_KEY]
    if values.get(COUNTRY_KEY) is not None:
        out[COUNTRY_KEY] = values[COUNTRY_KEY]
    return out


def load_global(store) -> dict:
    """Ustawienia wspólne z bazy (bezpieczne wartości). Pierwszy raz: przejmują wartości formatu „Domyślny”, więc nic
    się nie zmienia po aktualizacji."""
    raw = store.get_global_settings()
    if raw is None:
        raw = global_part(sanitize(store.get_format(DEFAULT_FORMAT)))
        store.save_global_settings(raw)
    return global_part(sanitize(raw))


# ------------------------------------------------------------------ opis panelu ustawień dla interfejsu (React)
# Jedno miejsce z etykietami, podpowiedziami i zakresami: panel w React jest z tego generowany (zakresy liczb bierzemy z SPEC,
# żeby nie rozjechały się z walidacją w `sanitize`). `when` = pole jest aktywne tylko, gdy warunek jest spełniony.
def _num(key: str, label: str, step: float, help: str = "", unit: str = "", when: dict | None = None) -> dict:
    default, _kind, lo, hi = SPEC[key]
    return {"key": key, "label": label, "kind": "number", "min": lo, "max": hi, "step": step, "int": isinstance(default, int),
            "help": help, "unit": unit, "when": when}


def _bool(key: str, label: str, help: str = "", when: dict | None = None) -> dict:
    return {"key": key, "label": label, "kind": "bool", "help": help, "when": when}


def _text(key: str, label: str, help: str = "", placeholder: str = "") -> dict:
    return {"key": key, "label": label, "kind": "text", "help": help, "placeholder": placeholder, "when": None}


def _choice(key: str, label: str, options: list, help: str = "", when: dict | None = None) -> dict:
    return {"key": key, "label": label, "kind": "choice", "options": [{"value": v, "label": t} for v, t in options],
            "help": help, "when": when}


def settings_ui(admin: bool = True) -> list[dict]:
    """Grupy ustawień: ``shared`` = wspólne dla wszystkich kont i formatów (`GLOBAL_KEYS`), pozostałe są osobiste (w formacie)."""
    from .eligibility import ALL_BODIES, FTL_MIN_LDM
    win = {"key": "s_win", "truthy": True}
    wk = {"key": "s_wk_on", "truthy": True}
    custom = {"key": "s_dlevel", "equals": "Własny"}
    dup_on = {"key": "s_dup", "truthy": True}
    groups = [
        {"id": "costs", "title": "Koszty i ceny", "shared": True, "open": False,
         "note": "Te ustawienia są jedne dla całej firmy: zmiana działa u wszystkich kont, we wszystkich formatach i w Kalkulatorze.",
         "fields": [
             _num("s_fuel", "Cena paliwa", 0.01, unit="EUR/l"), _num("s_cons", "Spalanie", 0.5, unit="l/100 km"),
             _num("s_toll", "Średnie myto", 0.01, "Stawka ogólna: dla krajów bez własnej stawki w tabeli poniżej i tam, gdzie nie znamy kilometrów w krajach.", unit="EUR/km"),
             {"key": COUNTRY_KEY, "label": "Myto i paliwo wg kraju", "kind": "countries", "when": None,
              "help": "Stawki dla wybranych krajów: myto EUR/km (np. według oficjalnych taryf dla 40 t) i stawka za litr paliwa (EUR/l) tam, gdzie auto jedzie. "
                      "Puste pole = stawka ogólna z góry. Liczą się dla tras wyznaczonych po drogach (kilometry w krajach wynikają z kształtu trasy); "
                      "ranking w Symulatorze przed wyznaczeniem tras używa stawek ogólnych."},
             _num("s_day", "Koszt dnia pracy", 10, "Auto + kierowca za jeden dzień pracy.", "EUR"),
             _num("s_chan", "Przeprawa przez La Manche", 10, "Eurotunel lub prom, za jedną przeprawę. 0 = opłata nie jest doliczana "
                  "(trasa i tak jest oznaczona).", "EUR"),
             _num("s_tun", "Płatny tunel alpejski", 10, "Za jeden tunel (Mont Blanc, Fréjus, Tauern…). 0 = nie doliczaj.", "EUR"),
             _bool("s_fxauto", "Kursy walut z NBP (co 12 godzin)", "Kursy PLN, GBP i CHF pobiera sam serwer z tabeli A NBP (kursy średnie); w ustawieniach zmieniają się dla wszystkich. Zakończone trasy zachowują liczby "
                   "z chwili zatwierdzenia, a ceny zleceń w trasach (EUR) nie są przeliczane. Wyłącz, żeby wpisać kursy ręcznie."),
             {"key": "fx_status", "label": "Kursy NBP", "kind": "fxstatus", "when": None, "help": ""},
             _num("s_pln", "Kurs PLN za 1 EUR", 0.05, "Ceny w ofertach w PLN/GBP/CHF są przeliczane na EUR po bieżących kursach - zmiana kursu przelicza także wczytane już oferty (poza cenami poprawionymi ręcznie).",
                  when={"key": "s_fxauto", "truthy": False}),
             _num("s_gbp", "Kurs: EUR za 1 GBP", 0.01, when={"key": "s_fxauto", "truthy": False}), _num("s_chf", "Kurs: EUR za 1 CHF", 0.01, when={"key": "s_fxauto", "truthy": False}),
             _bool("s_est", "Używaj cen szacunkowych", "Włącznik jest osobisty (w Twoim formacie); reguły są wspólne. Oferta bez ceny "
                   "dostaje cenę = stawka × LDM wg reguły dla kraju załadunku lub rozładunku i trafia do wariantów tylko, gdy ta cena "
                   "osiąga minimum."),
             _num("s_estratio", "Maks. przychód z szacunku / koszt zlecenia", 0.1,
                  "Cena szacunkowa jest używana tylko, gdy nie przekracza tylu razy kosztów samego zlecenia: paliwo + dni pracy + opłaty "
                  "drogowe za jego dystans (bez przepraw: promu, Eurotunelu i płatnych tuneli). 2,0 = koszt musi stanowić co najmniej 50% "
                  "przychodu; droższy szacunek jest odrzucany jak brak ceny. Nie dotyczy cen z ofert. 0 = bez limitu."),
             _num("s_minprice", "Oferty tańsze niż ... wyceniaj szacunkiem", 10,
                  "Oferta z ceną poniżej tej kwoty jest traktowana jak oferta bez ceny (taka cena bywa tylko symboliczna): dostaje cenę szacunkową wg reguł "
                  "poniżej, a cena z oferty zostaje widoczna w kolumnie „Cena oferty”. Gdy reguły nie dadzą szacunku (FTL, brak pasującej reguły, szacunek "
                  "odrzucony limitem kosztów), szacunek nie jest wyższy od ceny z oferty albo ceny szacunkowe są wyłączone, zostaje cena z oferty. 0 = wyłączone.", "EUR"),
             _bool("s_sh_on", "Osobne szacowanie krótkich tras", "Ładunek LTL bez ceny na trasie do podanej odległości dostaje stałą cenę zależną od LDM "
                   "(poniżej) zamiast stawki za LDM wg kraju. Dalsze trasy są szacowane regułami krajów jak dotąd. Dystans bierzemy z oferty, a gdy go nie ma - "
                   "szacujemy z położenia kodów pocztowych. Ładunek poniżej dolnej granicy LDM i FTL nie podpadają pod tę regułę."),
             _num("s_sh_km", "Krótka trasa: do", 10, "Włącznie. Powyżej tej odległości obowiązują reguły krajów.", "km", {"key": "s_sh_on", "truthy": True}),
             _num("s_sh_from", "Od ilu LDM", 0.1, "Ładunek mniejszy nie jest szacowany tą regułą (włącznie z tą wartością).", "LDM", {"key": "s_sh_on", "truthy": True}),
             _num("s_sh_p1", "Cena do progu LDM", 10, "Od dolnej granicy LDM do progu poniżej.", "EUR", {"key": "s_sh_on", "truthy": True}),
             _num("s_sh_split", "Próg wyższej ceny od", 0.1, "Od tylu LDM obowiązuje wyższa cena (domyślnie 4: przedział 1-3,9 LDM i 4-11,9 LDM).", "LDM", {"key": "s_sh_on", "truthy": True}),
             _num("s_sh_to", "Do ilu LDM", 0.1, "Włącznie; większe ładunki to FTL (bez cen szacunkowych).", "LDM", {"key": "s_sh_on", "truthy": True}),
             _num("s_sh_p2", "Cena od progu LDM", 10, "Od progu do górnej granicy LDM.", "EUR", {"key": "s_sh_on", "truthy": True}),
             {"key": RULES_KEY, "label": "Reguły cen szacunkowych", "kind": "rules", "when": None,
              "help": "Stawka EUR/LDM i minimalny przychód dla kraju załadunku („z kraju”), rozładunku („do kraju”) albo któregokolwiek "
                      "z nich; w polu Kraj można podać kilka kodów po przecinku. Gdy pasuje kilka reguł, obowiązuje najwyższa stawka. "
                      "Wyjątki: trasy (kraj załadunku > kraj rozładunku, np. GB>FR, * = każdy), których reguła nie dotyczy. "
                      "Reguły krajów nie dotyczą ofert krajowych (np. PL → PL); te szacuje tylko reguła krótkiej trasy. Trasy do limitu „krótkiej trasy” (wyżej) mają osobne szacowanie."},
         ]},
        {"id": "cargo", "title": "Ładunek i limity naczepy", "shared": True, "open": False,
         "note": "Wspólne dla wszystkich kont i formatów - te same zasady działają w Symulatorze i w Kalkulatorze.",
         "fields": [
             _num("s_tpl", "Przelicznik: ton na 1 LDM", 0.05,
                  "1 LDM = tyle ton (domyślnie 1,75). Gdy waga oferty nie zgadza się z LDM, czyli na 1 LDM przypada więcej ton, LDM = tony ÷ przelicznik "
                  "(np. 10 t przy 3 LDM = 5,71 LDM). Gdy LDM z oferty jest większy, niż wynika z wagi (ładunek lekki), zostaje bez zmian. "
                  "Brakujące LDM albo wagę uzupełnia ten sam przelicznik. 0 = bez przeliczania LDM.", "t/LDM"),
             _num("s_tplwarn", "Zaznacz ciężkie oferty od", 0.05,
                  "Oferta z większą liczbą ton na 1 LDM jest zaznaczona jasną czerwienią w tabelach zleceń (waga i LDM). Oferta NIE jest wykluczana - to tylko "
                  "ostrzeżenie. Dotyczy ofert częściowych (LTL): pełna naczepa (FTL) ma z natury ok. 1,76 t/LDM i nie jest zaznaczana. 0 = bez zaznaczania.", "t/LDM"),
             _num("s_stdldm", "Zwykła naczepa: LDM", 0.1,
                  "Ładunek (jedno zlecenie albo suma w wariancie) ponad tę wartość, a w limicie zestawu poniżej, jest liczony, ale oznaczony ⚠ (domyślnie 13,6).", "LDM"),
             _num("s_stdt", "Zwykła naczepa: waga", 0.5, "Jak wyżej, dla wagi (domyślnie 24 t).", "t"),
             _num("s_maxldm", "Limit zestawu: LDM", 0.1,
                  "Tyle metrów ładownych może być na naczepie w każdym punkcie trasy (domyślnie 15,6: np. dwa pakunki po 7 LDM). Pojedyncza oferta większa "
                  "niż limit ma status „Za duże dla naczepy”.", "LDM"),
             _num("s_maxt", "Limit zestawu: waga", 0.5, "Tyle ton może być na naczepie w każdym punkcie trasy (domyślnie 26).", "t"),
             _bool("s_swapfix", "Popraw zamienioną wagę i LDM",
                   "Gdy LDM z oferty przekracza limit zestawu, a waga mieści się w limicie LDM (typowo Timocom: „24 LDM / 13,6 t” zamiast „13,6 LDM / 24 t”), "
                   "obie wartości są zamieniane miejscami, a oferta oznaczona jasną czerwienią z ostrzeżeniem (w podpowiedzi widać, co było w ofercie). "
                   "Wyłączone = taka oferta zostaje „Za duża dla naczepy”."),
         ]},
        {"id": "fleet", "title": "Zestaw i oferty", "shared": False, "open": False,
         "note": "Oferty niespełniające warunków nie trafiają do wariantów (powód widać w tabeli).",
         "fields": [
             _bool("s_semi", "Tylko oferty dopuszczające naczepę", "Oferty tylko dla busa lub „solo” (bez „z naczepą”) odpadają, także gdy mówi o tym opis "
                   "(np. „tylko solówka”, „duże auto nie wjedzie”)."),
             {"key": "s_bodies", "label": "Nadwozia naszego zestawu", "kind": "multi", "when": None,
              "options": [{"value": b, "label": b} for b in ALL_BODIES],
              "help": "Oferta musi dopuszczać któreś z nich (brak informacji = pasuje). „Plandeka” z Timocom to to samo co „standard” z Trans.eu. "
                      "Bez „chłodni” odpadają też oferty z zakresem temperatury w opisie (np. „Temp 2-8C”)."},
             _bool("s_adr", "Mamy uprawnienia ADR", "Wyłączone: odpadają oferty z zaznaczonym ADR albo z ADR / numerem UN w opisie („no ADR” nie odpada)."),
             _bool("s_lift", "Mamy windę załadowczą", "Wyłączone: odpadają oferty z windą w dodatkach albo w opisie (winda, tail lift, Hebebühne)."),
             _bool("s_cab", "Wyklucz kabotaż", "Oferty, w których załadunek i rozładunek są w jednym obcym kraju (np. DE → DE), nie trafiają "
                   "do wariantów. PL → PL to dla nas zwykły transport krajowy i zostaje."),
             _bool("s_ftl", "Łącz też oferty FTL", f"FTL to oferta typu FTL albo powyżej {FTL_MIN_LDM:g} LDM (cały pojazd dla jednego "
                   "zleceniodawcy). Wyłączone: takie oferty odpadają także z rankingu FTL."),
             _bool("s_oversize", "Wyklucz ładunki ponadgabarytowe", "Wg wymiarów z opisu oferty: szerokość ponad 2,55 m, wysokość ponad 3 m albo "
                   "długość ponad 13,6 m. Domyślnie zostają w wariantach, oznaczone ⚠ (sprawdź naczepę i zezwolenia)."),
             _bool("s_expired", "Wyklucz oferty z minioną datą załadunku", "Oferta, której okno załadunku już się skończyło, nie trafia do wariantów (zlecenia „Sprawdzone” i „Fix” "
                   "zostają). Gdy minęła większość wczytanych ofert, traktujemy je jako zestaw archiwalny i nic nie odpada."),
             _bool("s_deposit", "Wyklucz oferty żądające wpłaty", "Opis mówi o kaucji albo pieniądzach do zapłacenia przez przewoźnika - "
                   "to typowy sposób oszustwa na giełdzie."),
         ]},
        {"id": "time", "title": "Czas i terminy", "shared": False, "open": False,
         "note": "Czas pracy kierowcy liczymy wg rozporządzenia 561/2006 i polskiej ustawy (opis: CZAS_PRACY.md): jazda 9 h (10 h dwa razy w tygodniu), przerwa 45 min po "
                 "4,5 h jazdy, doba z odpoczynkiem 13 h, 56 h jazdy w tygodniu i 90 h w dwóch tygodniach. Załadunek i rozładunek nie liczą się do limitu jazdy, "
                 "ale do czasu pracy i doby. Wyszarzone pola działają tylko przy włączonych oknach czasowych albo zasadach czasu pracy.",
         "fields": [
             _num("s_speed", "Średnia prędkość", 1, "Służy do szacowania czasu przejazdu i liczby dni pracy.", "km/h"),
             _num("s_hand", "Czas na załadunek / rozładunek", 0.5, "Liczony dla każdego załadunku i rozładunku; wlicza się do czasu "
                  "pracy i doby, ale nie do limitu jazdy.", "h"),
             _num("s_wph", "Postój w punkcie dodatkowym", 0.5, "Czas pracy doliczany za każdy obowiązkowy punkt dodatkowy.", "h"),
             _bool("s_wk_on", "Zasady czasu pracy kierowcy (561/2006)", "Wyłączone = dawny, uproszczony model: dzień pracy to 9 h jazdy i obsługi razem, "
                   "bez przerw i okna doby (zawyża liczbę dni przy trasach z załadunkami)."),
             _num("s_wk_drive", "Dzienny czas jazdy", 0.5, "Standardowo 9 h.", "h", wk),
             _num("s_wk_ext", "Wydłużenia jazdy do 10 h w tygodniu", 1, "Ile razy w tygodniu doba może mieć 10 h jazdy (standardowo 2, 0 = nigdy).", "razy", wk),
             _num("s_wk_work", "Maks. czas pracy w dobie", 0.5, "Jazda + załadunek, rozładunek i inne czynności. Norma na etacie to 8 h, "
                  "w systemie równoważnym można planować do 12 h (okno doby z odpoczynkiem 11 h to 13 h).", "h", wk),
             _num("s_wk_short", "Skrócone odpoczynki dobowe (9 h)", 1, "Ile razy między odpoczynkami tygodniowymi wolno skrócić odpoczynek dobowy do 9 h "
                  "(przepisy dopuszczają 3). Przy 0 każdy odpoczynek dobowy trwa tyle, co ustawiony niżej, a doba najwyżej 24 h minus ten odpoczynek.", "razy", wk),
             _num("s_drest", "Odpoczynek dobowy", 0.5, "Regularny odpoczynek dobowy (standardowo 11 h).", "h"),
             _num("s_wrest", "Odpoczynek tygodniowy", 1, "Po 56 h jazdy w tygodniu (albo po 90 h w dwóch tygodniach, albo najpóźniej po 6 dobach). Liczy się do kosztów "
                  "(w pełnych dobach: 45 h = 2 doby) i do harmonogramu.", "h"),
             _bool("s_win", "Uwzględniaj okna czasowe ofert", "Wariant musi mieścić się w oknach załadunku i rozładunku z ofert. Po "
                   "wyłączeniu harmonogram jest tylko pokazywany, a dni liczone prosto (wg zasad czasu pracy, bez czekania na okna)."),
             _num("s_open", "Przeładunki od", 1, "Gdy oferta podaje tylko datę, przeładunek jest możliwy w tych godzinach.", "godz.", win),
             _num("s_close", "Przeładunki do", 1, unit="godz.", when=win),
             _num("s_tol", "Tolerancja spóźnienia", 0.5, "O tyle godzin wolno się spóźnić na koniec okna.", "h", win),
             _bool("s_idle", "Doliczaj dni czekania do kosztów", "Gdy pojazd czeka na otwarcie okna, dni kalendarzowe ponad dni pracy "
                   "wchodzą do kosztów. Bez tego czekanie jest „za darmo”.", win),
         ]},
        {"id": "search", "title": "Szukanie doładunków", "shared": False, "open": True,
         "fields": [
             _num("s_detour", "Maks. odchylenie trasy", 10, "O ile km trasa połączonych zleceń może być dłuższa od najdłuższego z nich.", "km"),
             _num("s_gap", "Maks. różnica dat załadunku", 1, "Wstępny filtr przyspieszający szukanie: zlecenia z datami załadunku dalszymi "
                  "od siebie nie są łączone. Okna czasowe sprawdzają wykonalność dodatkowo. 0 = bez limitu.", "dni"),
             _num("s_maxord", "Maks. zleceń w wariancie", 1, "Górny limit liczby zleceń na jednej naczepie (poza limitami LDM i wagi zestawu z grupy „Ładunek i limity naczepy”)."),
             _num("s_topn", "Ile wariantów pokazać", 1),
             _choice("s_ncheck", "Dokładność szukania", [(10, "Szybko"), (20, "Standard"), (40, "Dokładnie")],
                     "Ile najlepszych wariantów (wg szacunku) sprawdzamy na rzeczywistych drogach przed ułożeniem rankingu. "
                     "Więcej = dokładniej, ale dłużej."),
         ]},
        {"id": "dups", "title": "Duplikaty ofert", "shared": False, "open": False,
         "fields": [
             _bool("s_dup", "Wykrywaj duplikaty", "To samo zlecenie wystawione kilka razy nie wchodzi do wariantów wielokrotnie. Zostaje oferta "
                   "pasująca do zestawu i z najwyższą ceną; reszta ma w tabeli powód „duplikat”."),
             _choice("s_dlevel", "Poziom wykrywania", [(n, n) for n in DUP_LEVELS],
                     "Łagodny: tylko kody pocztowe i bliskie punkty. Standard: dodatkowo ta sama miejscowość, okna dat i grupy "
                     "duplikatów. Mocny: większe promienie (usuwa najwięcej, kosztem rzadszych połączeń zleceń z tej samej okolicy). "
                     "Własny: ustaw wartości poniżej.", dup_on),
             _num("s_dpre", "Podobny kod: wspólne początkowe znaki", 1, "Gdy jeden koniec trasy ma identyczny kod, drugi może mieć "
                  "podobny: ten sam kraj i tyle samo pierwszych znaków. Więcej = ostrzej.", when=custom),
             _num("s_dgeo2", "Ten sam punkt na mapie: promień", 0.5, "Załadunek i rozładunek w tych samych punktach (w tym promieniu) "
                  "to duplikat. 0 = wyłącz.", "km", custom),
             _num("s_dvar", "Zapora w wariancie: promień", 1, "Zlecenia o załadunkach i rozładunkach w tym promieniu (zgodne daty) nigdy "
                  "nie trafią do jednego wariantu. 0 = wyłącz.", "km", custom),
             _bool("s_dagg", "Ostre wykrywanie: miejscowość, okna dat, grupy", when=custom),
             _num("s_dtwin", "Identyczny ładunek: promień", 10, "Zlecenia LTL z tą samą parą krajów, wagą, LDM, ceną z oferty i datą, których załadunki i rozładunki "
                  "leżą w tym promieniu, to jedna oferta rozesłana z różnymi adresami - zostaje najlepsza. 0 = wyłącz.", "km", dup_on),
         ]},
        {"id": "truck", "title": "Wymiary zestawu i trasy", "shared": False, "open": False,
         "fields": [
             _bool("s_avoidch", "Omijaj Szwajcarię", "Trasa nie przejedzie przez Szwajcarię; jeśli serwer jej nie wyłącza, aplikacja "
                   "szuka objazdu."),
             _num("s_gvw", "DMC zestawu", 0.5, unit="t"), _num("s_axle", "Nacisk osi", 0.5, unit="t"),
             _num("s_h", "Wysokość", 0.05, unit="m"), _num("s_w", "Szerokość", 0.05, unit="m"), _num("s_len", "Długość", 0.05, unit="m"),
             _bool("s_hz", "ADR / materiały niebezpieczne", "Trasuje wszystkie trasy jak dla ładunku ADR (omija drogi i tunele zakazane dla ADR)."),
         ]},
    ]
    if admin:
        groups.append({"id": "tech", "title": "Techniczne (administrator)", "shared": False, "open": False,
                       "fields": [_choice("s_provider", "Silnik tras", [(p, p) for p in PROVIDERS],
                                          "Adres serwera Valhalla i klucz ORS ustawia się w środowisku serwera (VALHALLA_URL, ORS_API_KEY)."),
                                  _text("s_transeu_url", "Adres wyszukiwania na Trans.eu (opcjonalnie, wspólny)",
                                        "Szablon adresu, który otwiera wyszukiwanie ładunków na Trans.eu dla wybranego zlecenia. Podstaw: {from_country} {from_postal} "
                                        "{from_city} {to_country} {to_postal} {to_city} {date_from} {date_to} (wartości są kodowane do adresu). Bez szablonu przyciski "
                                        "otwierające są ukryte, a kryteria zostają do skopiowania. Adres znajdziesz, wyszukując ręcznie na Trans.eu i kopiując adres "
                                        "z paska przeglądarki (jeśli wyszukiwanie go zmienia).", "https://…")]})
    return groups
