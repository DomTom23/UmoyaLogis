"""Ustawienia zapisywane jako nazwane „formaty” (np. „Andrzej”, „Ania”) oraz jako ustawienia wspólne.

Każde ustawienie z panelu bocznego ma stały klucz w `st.session_state` (prefiks ``s_``). Format to słownik
klucz -> wartość zapisany w bazie; zmiana ustawienia zapisuje się w aktywnym formacie od razu, a wybór innego formatu
wczytuje jego wartości. Hasła i klucze API nie są zapisywane.

**Ustawienia wspólne** (`GLOBAL_KEYS`: koszty pojazdu, kursy walut i reguły cen szacunkowych) nie należą do żadnego formatu:
są jedne dla wszystkich kont i formatów (`load_global` / `Store.save_global_settings`), bo dotyczą firmy, a nie osoby.
"""
from __future__ import annotations

DEFAULT_FORMAT = "Domyślny"
RULES_KEY = "s_rules"          # reguły cen szacunkowych (lista słowników z edytora tabeli)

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
    "s_semi": (True, "bool"), "s_adr": (False, "bool"), "s_lift": (False, "bool"), "s_cab": (True, "bool"),
    "s_ftl": (True, "bool"),
    "s_dup": (True, "bool"), "s_dpre": (3, "num", 2, 5), "s_dgeo2": (10.0, "num", 0.0, 50.0), "s_dvar": (50.0, "num", 0.0, 100.0), "s_dagg": (True, "bool"),      # s_dgeo2 zastąpiło s_dgeo (3 km)
    "s_est": (True, "bool"), "s_avoidch": (True, "bool"),
    "s_estratio": (2.0, "num", 0.0, 10.0), "s_gbp": (1.16, "num", 0.5, 2.0), "s_chf": (1.07, "num", 0.5, 2.0),            # EUR za 1 GBP / 1 CHF (PLN: s_pln = PLN za 1 EUR)
    "s_dlevel": ("Standard", "text"),                                                # poziom wykrywania duplikatów (DUP_PRESETS) albo „Własny”
    "s_gvw": (40.0, "num", 3.5, 60.0), "s_axle": (11.5, "num", 3.0, 13.0), "s_h": (4.0, "num", 2.0, 4.5),
    "s_w": (2.55, "num", 2.0, 2.6), "s_len": (16.5, "num", 6.0, 18.75), "s_hz": (False, "bool"),
    # ustawienia z zakładki „Dane” i „Start”
    "opt_online": (True, "bool"), "opt_drop": (False, "bool"), "opt_history": (True, "bool"),
    "origin_country": ("PL", "text"), "origin_postal": ("", "text"),
}
# Ustawienia wspólne dla wszystkich kont i formatów (koszty pojazdu, kursy walut; do tego reguły cen szacunkowych: RULES_KEY)
GLOBAL_KEYS = ("s_fuel", "s_cons", "s_toll", "s_day", "s_chan", "s_tun", "s_pln", "s_gbp", "s_chf", "s_estratio")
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
    rules = d.get(RULES_KEY)
    if isinstance(rules, list) and all(isinstance(r, dict) for r in rules):
        from .pricing import migrate_rule_records
        out[RULES_KEY] = migrate_rule_records(rules)
    return out


def snapshot(state, rules_records: list | None = None) -> dict:
    """Ustawienia formatu (bez wspólnych) z `st.session_state` jako słownik do zapisu."""
    return {k: state[k] for k in FORMAT_KEYS if k in state}


def global_snapshot(state, rules_records: list | None) -> dict:
    """Bieżące ustawienia wspólne z `st.session_state` (+ reguły cen) jako słownik do zapisu."""
    snap = {k: state[k] for k in GLOBAL_KEYS if k in state}
    if rules_records is not None:
        snap[RULES_KEY] = rules_records
    return snap


def global_part(values: dict) -> dict:
    """Z pełnych (sanityzowanych) ustawień zostawia tylko wspólne."""
    out = {k: values[k] for k in GLOBAL_KEYS if k in values}
    if values.get(RULES_KEY) is not None:
        out[RULES_KEY] = values[RULES_KEY]
    return out


def load_global(store) -> dict:
    """Ustawienia wspólne z bazy (bezpieczne wartości). Pierwszy raz: przejmują wartości formatu „Domyślny”, więc nic
    się nie zmienia po aktualizacji."""
    raw = store.get_global_settings()
    if raw is None:
        raw = global_part(sanitize(store.get_format(DEFAULT_FORMAT)))
        store.save_global_settings(raw)
    return global_part(sanitize(raw))
