"""Archiwum zakończonych tras: płaskie rekordy do analiz (trasa i jej zlecenia), poprawki zamrożonej migawki oraz eksport (Excel, CSV).

Trasa kończona w Kalkulatorze zapisuje się tu w chwili zakończenia: liczby (km, koszty, przychód, zysk) są wtedy zamrożone i nie zmieniają się
po późniejszej zmianie stawek. Bez zależności od interfejsu - funkcje czyste na słownikach (arkusz trasy z ``WorkspaceService.variant_sheet``
i plan wariantu); zapis do bazy robi ``Store.finish_route``.
"""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta

from . import route_sheet as rsh


def _iso(s) -> str | None:
    """„dd.mm.RRRR” (data z arkusza) -> „RRRR-MM-DD” (do analiz); nierozpoznane = None."""
    try:
        return datetime.strptime(str(s), "%d.%m.%Y").date().isoformat() if s else None
    except ValueError:
        return None


def _r(x, n: int = 2):
    return None if x is None else round(float(x), n)


def _div(a, b, n: int = 2):
    return round(float(a) / float(b), n) if a is not None and b else None


def _city(city, cell) -> str:
    """Miejscowość z oferty, a gdy jej brak - nazwa odczytana z kodu pocztowego (komórka arkusza „DE · Berlin”)."""
    city = (city or "").strip()
    if city:
        return city
    text = str(cell or "")
    return text.split(" · ", 1)[1].strip() if " · " in text else ""


def build_record(route: dict, vehicle: dict, sheet: dict, plan: dict, fmt: str, n_variants: int, finished_at: str, finished_by: str) -> dict:
    """Rekord trasy do tabeli ``archive_routes`` (kolumny ``Store.ARCHIVE_ROUTE_COLS``) z arkusza wariantu końcowego i jego planu."""
    row, cost, info, sched = sheet.get("row") or {}, sheet.get("cost") or {}, sheet.get("route_info") or {}, sheet.get("schedule") or {}
    orders = plan.get("orders", [])
    km = info.get("km") if info.get("km") is not None else row.get("Km")
    days = row.get("Dni trasy")
    revenue = row.get("Łącznie (€)")                              # fracht + dodatkowe wynagrodzenie zleceń anulowanych (jak w arkuszu)
    profit = cost.get("profit") if cost else row.get("Marża łącznie (€)")
    total = cost.get("total") if cost else row.get("Koszt razem (€)")
    limits = sheet.get("limits") or {}
    return {
        "code": route["code"], "scope": route.get("scope", "group"), "owner": route.get("owner", ""), "vehicle_id": int(vehicle["id"]),
        "vehicle": vehicle.get("name", ""), "variant_id": sheet.get("variant_id"), "variant_label": sheet.get("label", ""),
        "n_variants": int(n_variants), "format_name": fmt, "started_at": route.get("started_at"), "finished_at": finished_at, "finished_by": finished_by,
        "start_date": _iso(row.get("Start/Załadunek")), "end_date": _iso(row.get("Koniec/Rozładunek")),
        "from_place": row.get("Skąd"), "to_place": row.get("Dokąd"),
        "n_orders": len(orders), "n_cancelled": sum(1 for o in orders if o.get("cancelled")),
        "days": int(days) if days else None, "km": _r(km, 0), "loaded_km": _r(cost.get("loaded_km"), 0), "empty_km": _r(cost.get("empty_km"), 0),
        "drive_h": _r(cost.get("drive_h"), 1),
        "freight_eur": _r(row.get("Frachty (€)")), "extra_eur": _r(row.get("Dodatkowe wynagrodzenie (€)")), "revenue_eur": _r(revenue),
        "cost_eur": _r(total), "fuel_eur": _r(cost.get("fuel")), "tolls_eur": _r(cost.get("tolls")), "labor_eur": _r(cost.get("labor")),
        "fees_eur": _r(cost.get("fees")), "idle_eur": _r(cost.get("idle_cost")),
        "profit_eur": _r(profit), "margin_pct": _r(profit / revenue * 100, 1) if profit is not None and revenue else None,
        "profit_per_km": _div(profit, km), "profit_per_day": _div(profit, days),
        "peak_ldm": _r(cost.get("peak_ldm"), 1), "peak_weight_t": _r(cost.get("peak_weight_t"), 1),
        "max_ldm": limits.get("max_ldm"), "max_weight_t": limits.get("max_weight_t"),
        "evaluated": int(bool(sheet.get("evaluated"))),
        "routing_ok": int(bool(info) and bool(info.get("real")) and not info.get("straight_legs")),
        "in_windows": int(bool(sched["feasible"])) if sched else None, "late_h": _r(sched.get("max_late_h"), 1) if sched else None,
        "driver": route.get("driver", "") or "",
    }


def build_orders(sheet: dict, plan: dict) -> list[dict]:
    """Wiersze tabeli ``archive_orders`` (kolumny ``Store.ARCHIVE_ORDER_COLS``): zlecenia trasy w kolejności planu, z kosztami przypadającymi na zlecenie."""
    out = []
    for i, (o, ch) in enumerate(zip(plan.get("orders", []), sheet.get("children", []))):
        ud = rsh._d(o.get("unload_date"))
        term = int(o["pay_term_days"]) if o.get("pay_term_days") else None
        out.append({
            "pos": i + 1, "order_code": ch.get("Nr trasy/zlecenia"), "order_id": o.get("id"), "client": o.get("client") or "",
            "dispatcher": o.get("dispatcher") or "",
            "from_country": o.get("start_country"), "from_postal": o.get("start_postal"), "from_city": _city(o.get("start_city"), ch.get("Skąd")),
            "to_country": o.get("end_country"), "to_postal": o.get("end_postal"), "to_city": _city(o.get("end_city"), ch.get("Dokąd")),
            "load_date": o.get("load_date"), "unload_date": o.get("unload_date"),
            "ldm": o.get("ldm"), "weight_t": o.get("weight_t"), "km": ch.get("Km"),
            "price_eur": o.get("price_eur"), "extra_eur": o.get("extra_pay_eur") or 0.0, "total_eur": ch.get("Łącznie (€)"),
            "cancelled": int(bool(o.get("cancelled"))), "estimated": int(bool(o.get("price_estimated"))),
            "cost_eur": ch.get("Koszt razem (€)"), "fuel_eur": ch.get("Paliwo (€)"), "tolls_eur": ch.get("Opłaty drogowe (€)"),
            "fees_eur": ch.get("Prom/tunel (€)"), "margin_eur": ch.get("Marża łącznie (€)"), "margin_per_km": ch.get("Marża €/km"),
            "rate_per_km": ch.get("Stawka €/km"),
            "pay_status": o.get("pay_status") or rsh.PAY_STATUSES[0], "pay_term_days": term,
            "pay_due": (ud + timedelta(days=term)).isoformat() if ud and term else None, "note": o.get("note") or "",
        })
    return out


def build_countries(sheet: dict) -> list[dict]:
    """Wiersze tabeli ``archive_countries``: kilometry, myto i paliwo trasy w krajach (z kosztów arkusza)."""
    return [{"cc": r["cc"], "km": r.get("km"), "tolls_eur": r.get("toll"), "fuel_eur": r.get("fuel")} for r in sheet.get("by_country") or []]


# Po zakończeniu trasy zmieniają się tylko pola, które nie wpływają na koszty ani przychód: płatności, dyspozytor i uwaga zlecenia.
DONE_EDITABLE = ("pay_status", "pay_term_days", "dispatcher", "note")


def patch_payments(sheet: dict, plan: dict, version: int, user: str, at: str) -> dict:
    """Nowa migawka arkusza z poprawionymi płatnościami (z ``plan``): liczby trasy zostają, zmieniają się komórki płatności zleceń, uwaga i wersja."""
    by_id = {o["id"]: o for o in plan.get("orders", [])}
    children = [{**ch, **rsh.payment_cells(by_id[ch["order_id"]])} if ch.get("order_id") in by_id else ch for ch in sheet.get("children", [])]
    orders = [{**od, "note": by_id[od["id"]].get("note")} if od.get("id") in by_id else od for od in sheet.get("orders", [])]
    return {**sheet, "children": children, "orders": orders, "version": version, "updated_by": user, "updated_at": at, "note": plan.get("note", "")}


def totals(routes: list[dict]) -> dict:
    """Sumy po tras w archiwum (do paska podsumowania): liczba tras i zleceń, km, dni, przychód, koszt, zysk oraz średnia marża i zysk na km."""
    def total(key: str) -> float:
        return round(sum(float(r.get(key) or 0) for r in routes), 2)
    revenue, profit, km = total("revenue_eur"), total("profit_eur"), total("km")
    return {"routes": len(routes), "orders": int(total("n_orders")), "km": km, "days": int(total("days")), "revenue_eur": revenue,
            "cost_eur": total("cost_eur"), "profit_eur": profit, "margin_pct": round(profit / revenue * 100, 1) if revenue else None,
            "profit_per_km": round(profit / km, 2) if km else None}


# ---------------------------------------------------------------- eksport
ROUTE_COLUMNS = [                                                      # (klucz rekordu, nagłówek, format Excela)
    ("code", "Nr trasy", None), ("vehicle", "Pojazd", None), ("driver", "Kierowca", None), ("variant_label", "Wariant końcowy", None), ("n_variants", "Wariantów", "0"),
    ("start_date", "Start", "date"), ("end_date", "Koniec", "date"), ("from_place", "Skąd", None), ("to_place", "Dokąd", None),
    ("n_orders", "Zleceń", "0"), ("n_cancelled", "Anulowanych", "0"), ("days", "Dni", "0"), ("km", "Km", "#,##0"),
    ("loaded_km", "Km z ładunkiem", "#,##0"), ("empty_km", "Km puste", "#,##0"), ("drive_h", "Godziny jazdy", "0.0"),
    ("freight_eur", "Frachty (€)", "#,##0.00"), ("extra_eur", "Dodatkowe wynagrodzenie (€)", "#,##0.00"), ("revenue_eur", "Przychód (€)", "#,##0.00"),
    ("cost_eur", "Koszt razem (€)", "#,##0.00"), ("fuel_eur", "Paliwo (€)", "#,##0.00"), ("tolls_eur", "Opłaty drogowe (€)", "#,##0.00"),
    ("labor_eur", "Praca kierowcy (€)", "#,##0.00"), ("fees_eur", "Prom/tunel i płatne odcinki (€)", "#,##0.00"), ("idle_eur", "Postój (€)", "#,##0.00"),
    ("profit_eur", "Marża łącznie (€)", "#,##0.00;[Red]-#,##0.00"), ("margin_pct", "Marża od przychodu (%)", "0.0;[Red]-0.0"),
    ("profit_per_km", "Marża €/km", "0.00;[Red]-0.00"), ("profit_per_day", "Marża €/dzień", "#,##0.00;[Red]-#,##0.00"),
    ("peak_ldm", "Największe LDM", "0.0"), ("peak_weight_t", "Największa waga (t)", "0.0"),
    ("routing_ok", "Trasa po drogach", "tak/nie"), ("in_windows", "W oknach czasowych", "tak/nie"),
    ("finished_at", "Zakończono", "datetime"), ("finished_by", "Zakończył(a)", None), ("format_name", "Format ustawień", None),
]
ORDER_COLUMNS = [
    ("route_code", "Nr trasy", None), ("vehicle", "Pojazd", None), ("order_code", "Nr zlecenia", None), ("order_id", "Numer z oferty", None),
    ("client", "Zleceniodawca", None), ("dispatcher", "Dyspozytor", None),
    ("from_country", "Kraj załadunku", None), ("from_postal", "Kod załadunku", None), ("from_city", "Miejscowość załadunku", None),
    ("to_country", "Kraj rozładunku", None), ("to_postal", "Kod rozładunku", None), ("to_city", "Miejscowość rozładunku", None),
    ("load_date", "Załadunek", "date"), ("unload_date", "Rozładunek", "date"),
    ("ldm", "LDM", "0.0"), ("weight_t", "Waga (t)", "0.0"), ("km", "Km", "#,##0"),
    ("price_eur", "Fracht (€)", "#,##0.00"), ("extra_eur", "Dodatkowe wynagrodzenie (€)", "#,##0.00"), ("total_eur", "Łącznie (€)", "#,##0.00"),
    ("cancelled", "Anulowane", "tak/nie"), ("estimated", "Cena szacunkowa", "tak/nie"),
    ("cost_eur", "Koszt zlecenia (€)", "#,##0.00"), ("fuel_eur", "Paliwo (€)", "#,##0.00"), ("tolls_eur", "Opłaty drogowe (€)", "#,##0.00"),
    ("fees_eur", "Prom/tunel (€)", "#,##0.00"), ("margin_eur", "Marża (€)", "#,##0.00;[Red]-#,##0.00"), ("margin_per_km", "Marża €/km", "0.00;[Red]-0.00"),
    ("rate_per_km", "Stawka €/km", "0.00"), ("pay_status", "Płatność", None), ("pay_term_days", "Termin płatności (dni)", "0"),
    ("pay_due", "Płatność do", "date"), ("note", "Uwaga", None),
]
COUNTRY_COLUMNS = [("route_code", "Nr trasy", None), ("vehicle", "Pojazd", None), ("cc", "Kraj", None), ("km", "Km", "#,##0"),
                   ("tolls_eur", "Myto (€)", "#,##0.00"), ("fuel_eur", "Paliwo (€)", "#,##0.00")]
ASSUMPTION_COLUMNS = [("fuel_eur_l", "Paliwo (€/l)"), ("cons_l_100km", "Spalanie (l/100 km)"), ("toll_eur_km", "Myto (€/km)"), ("day_cost_eur", "Dzień pracy (€)"),
                      ("speed_kmh", "Prędkość (km/h)"), ("handling_h", "Postój na punkt (h)"), ("channel_eur", "Prom (€)"), ("tunnel_eur", "Tunel (€)"),
                      ("windows", "Okna czasowe"), ("pln_per_eur", "Kurs PLN za 1 EUR"), ("eur_per_gbp", "Kurs EUR za 1 GBP"), ("eur_per_chf", "Kurs EUR za 1 CHF"), ("fx_source", "Źródło kursów")]


def _with_route(rows: list[dict], routes: list[dict]) -> list[dict]:
    """Zlecenia z kodem trasy i pojazdem (do tabeli „Zlecenia”)."""
    meta = {r["route_id"]: r for r in routes}
    return [{**o, "route_code": meta.get(o["route_id"], {}).get("code", ""), "vehicle": meta.get(o["route_id"], {}).get("vehicle", "")} for o in rows]


def _cell(v, fmt):
    if v is None or v == "":
        return None
    if fmt == "tak/nie":
        return "tak" if v else "nie"
    if fmt == "date":
        try:
            return date.fromisoformat(str(v)[:10])
        except ValueError:
            return v
    if fmt == "datetime":
        try:
            return datetime.fromisoformat(str(v))
        except ValueError:
            return v
    return v


def archive_to_xlsx(routes: list[dict], orders: list[dict], scope_label: str, user: str, countries: list[dict] | None = None) -> bytes:
    """Excel z archiwum: arkusze „Trasy” (jedna trasa = jeden wiersz), „Zlecenia” (jedno zlecenie = jeden wiersz, z kodem trasy) i „Założenia”
    (stawki, z których policzono koszty każdej trasy) - gotowe do tabel przestawnych."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    head_fill = PatternFill("solid", fgColor="1F3A5F")

    def sheet(ws, columns, rows):
        for c, (_, label, _) in enumerate(columns, start=1):
            cell = ws.cell(row=1, column=c, value=label)
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
            ws.column_dimensions[get_column_letter(c)].width = max(10, min(34, len(label) + 4))
        ws.row_dimensions[1].height = 32
        for r, rec in enumerate(rows, start=2):
            for c, (key, _, fmt) in enumerate(columns, start=1):
                v = _cell(rec.get(key), fmt)
                cell = ws.cell(row=r, column=c, value=v)
                if isinstance(v, str) and v.startswith(("=", "+", "-", "@")):
                    cell.data_type = "s"                              # tekst z oferty nigdy nie jest formułą
                if fmt in ("date",):
                    cell.number_format = "dd.mm.yyyy"
                elif fmt == "datetime":
                    cell.number_format = "dd.mm.yyyy hh:mm"
                elif fmt and fmt != "tak/nie":
                    cell.number_format = fmt
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(len(rows) + 1, 1)}"

    wb = Workbook()
    ws = wb.active
    ws.title = "Trasy"
    sheet(ws, ROUTE_COLUMNS, routes)
    sheet(wb.create_sheet("Zlecenia"), ORDER_COLUMNS, _with_route(orders, routes))
    sheet(wb.create_sheet("Kraje"), COUNTRY_COLUMNS, _with_route(countries or [], routes))
    wa = wb.create_sheet("Założenia")
    cols = [("code", "Nr trasy", None), ("vehicle", "Pojazd", None)] + [(k, lbl, None) for k, lbl in ASSUMPTION_COLUMNS]
    sheet(wa, cols, [{**r, **{k: ("tak" if v else "nie") if k == "windows" else v for k, v in (r.get("assumptions") or {}).items()}} for r in routes])
    info = wb.create_sheet("Informacje")
    for line in (("Archiwum zakończonych tras", ""), ("Tryb pracy", scope_label), ("Wygenerowano", datetime.now().strftime("%d.%m.%Y %H:%M")),
                 ("Użytkownik", user or "—"), ("Tras", len(routes)), ("Zleceń", len(orders)),
                 ("Uwaga", "Liczby trasy (km, koszty, przychód, zysk) są zamrożone w chwili zakończenia trasy; później zmieniają się tylko płatności.")):
        info.append(list(line))
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 26, 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def archive_to_csv(rows: list[dict], kind: str = "routes", routes: list[dict] | None = None) -> bytes:
    """CSV (średniki, przecinek dziesiętny, BOM - tak otwiera go polski Excel) trasy albo zleceń archiwum."""
    columns = {"routes": ROUTE_COLUMNS, "orders": ORDER_COLUMNS, "countries": COUNTRY_COLUMNS}[kind]
    data = rows if kind == "routes" else _with_route(rows, routes or [])

    def esc(v, fmt) -> str:
        v = _cell(v, fmt)
        if v is None:
            return ""
        if isinstance(v, datetime):
            t = v.strftime("%Y-%m-%d %H:%M")
        elif isinstance(v, date):
            t = v.isoformat()
        elif isinstance(v, float):
            t = f"{v:g}".replace(".", ",")
        else:
            t = str(v)
        if t.startswith(("=", "+", "-", "@")) and not isinstance(v, (int, float)):
            t = "'" + t                                              # ochrona przed formułami w Excelu
        return f'"{t.replace(chr(34), chr(34) * 2)}"' if any(ch in t for ch in ';"\n\r') else t

    lines = [";".join(esc(lbl, None) for _, lbl, _ in columns)]
    lines += [";".join(esc(rec.get(k), f) for k, _, f in columns) for rec in data]
    return ("﻿" + "\r\n".join(lines) + "\r\n").encode("utf-8")
