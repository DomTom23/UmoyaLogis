"""Które oferty nadają się dla naszego zestawu (ciągnik z naczepą): pojazd, nadwozie, ADR, winda, FTL."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .needs import adr_state, cooling_reason, lift_state, needs_mega, small_vehicle_reason
from .offer_text import asks_for_payment, oversize_reason

FTL_MIN_LDM = 11.9          # zlecenie powyżej tylu LDM to FTL (cały pojazd), niezależnie od typu podanego w ofercie

DEFAULT_BODIES = ("firanka", "standard", "mega")
ALL_BODIES = ("firanka", "standard", "mega", "jumbo", "plandeka", "chłodnia", "izoterma", "skrzynia",
              "sztywna zabudowa", "walkingfloor", "coilmulde", "platforma", "niskopodwoziowy", "inne")


@dataclass(frozen=True)
class FleetProfile:
    semi_trailer_only: bool = True               # oferty tylko dla busa / solo (bez "z naczepą") odpadają
    accepted_bodies: tuple = DEFAULT_BODIES      # oferta musi dopuszczać choć jedno z tych nadwozi
    adr: bool = False                            # mamy uprawnienia ADR
    tail_lift: bool = False                      # mamy windę załadowczą
    allow_ftl: bool = True                       # FTL = cały pojazd dla jednego zleceniodawcy
    exclude_cabotage: bool = True                # kabotaż: załadunek i rozładunek w tym samym obcym kraju
    home_country: str = "PL"                     # kraj firmy: przewóz wewnątrz niego to zwykły transport krajowy, nie kabotaż
    exclude_oversize: bool = False               # ładunek szerszy / wyższy / dłuższy niż naczepa (wymiary z opisu)
    exclude_deposit: bool = True                 # zleceniodawca żąda od przewoźnika kaucji albo wpłaty


def is_ftl(df: pd.DataFrame) -> pd.Series:
    """FTL = typ „FTL" z oferty albo więcej niż ``FTL_MIN_LDM`` LDM (brak LDM nie czyni zlecenia FTL)."""
    ldm = pd.to_numeric(df["ldm"], errors="coerce") if "ldm" in df.columns else pd.Series(float("nan"), index=df.index)
    typ = df["load_type"].fillna("").astype(str).str.strip().str.upper() if "load_type" in df.columns else pd.Series("", index=df.index)
    return (typ == "FTL") | (ldm > FTL_MIN_LDM)


BODY_ALIASES = {"plandeka": ("plandeka", "standard", "firanka"), "standard": ("standard", "plandeka")}     # „Plandeka” z Timocom to „standard” z Trans.eu: zwykła naczepa plandekowa


def _body_ok(body: str, accepted: tuple) -> bool:
    toks = [t.split("(")[0].strip().lower() for t in body.split(",") if t.strip()]
    return not toks or any(a in accepted for t in toks for a in BODY_ALIASES.get(t, (t,)))


def check_eligibility(df: pd.DataFrame, fleet: FleetProfile) -> pd.Series:
    """Powód wykluczenia dla każdej oferty ('' = nadaje się)."""
    reasons = []
    ftl = is_ftl(df)
    for r, r_ftl in zip(df.itertuples(), ftl):
        why = []
        if getattr(r, "status", "") == "Za duże dla naczepy":
            why.append("za duże dla naczepy")
        veh = (getattr(r, "vehicles", "") or "")
        desc = str(getattr(r, "description", "") or "")
        if fleet.semi_trailer_only and veh and "z naczepą" not in veh:
            why.append("pojazd bez naczepy")
        elif fleet.semi_trailer_only and (small := small_vehicle_reason(desc)):
            why.append(f"pojazd bez naczepy (w opisie „{small}”)")
        body = (getattr(r, "body", "") or "")
        if not _body_ok(body, fleet.accepted_bodies):
            why.append("nadwozie: " + body.split(",")[0].split("(")[0].strip())
        elif "chłodnia" not in fleet.accepted_bodies and (cold := cooling_reason(desc)):
            why.append(f"wymaga chłodni (w opisie „{cold}”)")
        elif "mega" not in fleet.accepted_bodies and needs_mega(desc):
            why.append("nadwozie: mega")
        extras = (getattr(r, "extras", "") or "")
        # opis rozstrzyga w obie strony: „ADR un3480” bez zaznaczonego pola to ADR, a „no ADR” zdejmuje dodatek dopisany z samego słowa w opisie
        if not fleet.adr and (adr := adr_state(desc)) is not False and (adr or "ADR" in extras):
            why.append("ADR")
        if not fleet.tail_lift and (lift := lift_state(desc)) is not False and (lift or "Winda" in extras):
            why.append("wymaga windy")
        if fleet.exclude_oversize and desc and (big := oversize_reason(desc)):
            why.append(f"ponadgabaryt ({big})")
        if fleet.exclude_deposit and desc and asks_for_payment(desc):
            why.append("żąda wpłaty od przewoźnika (ryzyko oszustwa)")
        if fleet.exclude_cabotage and getattr(r, "start_country", "") and \
                getattr(r, "start_country", "") == getattr(r, "end_country", None) and r.start_country != fleet.home_country:
            why.append("kabotaż (ten sam kraj)")
        if not fleet.allow_ftl and r_ftl:
            why.append("FTL")
        reasons.append(", ".join(why))
    return pd.Series(reasons, index=df.index)
