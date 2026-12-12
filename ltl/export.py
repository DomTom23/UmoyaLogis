"""Eksport tabeli tras i zleceń do Excela (.xlsx): układ jak w arkuszu firmy (wiersz trasy + wiersze jej zleceń)."""
from __future__ import annotations

import io
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .route_sheet import COLUMNS

DATE_COLS = ("Start/Załadunek", "Koniec/Rozładunek", "Płatność do")
FORMATS = {
    "Dni trasy": "0", "Km": "#,##0", "LDM": "0.0", "Waga (t)": "0.0",
    "Stawka €/km": "0.00", "€/LDM": "0.00", "Marża €/km": "0.00;[Red]-0.00", "Marża łącznie (€)": "#,##0.00;[Red]-#,##0.00",
    **{c: "#,##0.00" for c in ("Frachty (€)", "Dodatkowe wynagrodzenie (€)", "Łącznie (€)", "Koszt razem (€)", "Koszt dzienny (€)",
                               "Paliwo (€)", "Opłaty drogowe (€)", "Prom/tunel (€)")},
}
WIDTHS = {"Nr trasy/zlecenia": 24, "Skąd": 20, "Dokąd": 20, "Zleceniodawca": 34, "Dyspozytor": 20, "Płatność status": 16,
          "Termin płatności": 15, "Dodatkowe wynagrodzenie (€)": 18, "Marża łącznie (€)": 16}
HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
ROUTE_FILL = PatternFill("solid", fgColor="E8EEF7")
EST_FILL = PatternFill("solid", fgColor="FEF3C7")           # cena szacunkowa (nie z oferty)
THIN = Side(style="thin", color="D5DCE8")


def _date(s):
    try:
        return datetime.strptime(str(s), "%d.%m.%Y").date()
    except (TypeError, ValueError):
        return None


def _put(ws, r: int, row: dict, route: bool, est_note: str = "") -> None:
    for c, col in enumerate(COLUMNS, start=1):
        v = row.get(col)
        if col in DATE_COLS and v:
            v = _date(v) or v
        elif col == "Anulowane":
            v = "TAK" if v else None
        cell = ws.cell(row=r, column=c, value=v if v not in ("", None) else None)
        if isinstance(v, str) and v.startswith(("=", "+", "-", "@")):
            cell.data_type = "s"                  # tekst z oferty (np. nazwa firmy) nigdy nie jest formułą
        cell.border = Border(bottom=THIN)
        if col in FORMATS:
            cell.number_format = FORMATS[col]
        elif isinstance(v, date):
            cell.number_format = "dd.mm.yyyy"
        if route:
            cell.font = Font(bold=True)
            cell.fill = ROUTE_FILL
        if col == "Nr trasy/zlecenia" and not route:
            cell.alignment = Alignment(indent=2)
        if est_note and col == "Frachty (€)":                  # cena szacunkowa: żółte tło, kursywa i komentarz z opisem wyliczenia
            cell.fill = EST_FILL
            cell.font = Font(bold=route, italic=True, color="92400E")
            cell.comment = Comment(est_note, "Kalkulator", width=380, height=140)


def fleet_to_xlsx(vehicle: dict, routes: list[dict], scope_label: str, user: str) -> bytes:
    """``routes``: wynik ``WorkspaceService.fleet`` (trasa: ``row`` + ``children``)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Trasy i zlecenia"
    for c, col in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=c, value=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(c)].width = WIDTHS.get(col, 13)
    ws.row_dimensions[1].height = 32
    r = 2
    for route in routes:
        est = route.get("estimated_orders") or []
        _put(ws, r, route["row"], route=True,
             est_note=("W frachcie są ceny szacunkowe (nie z ofert):\n" + "\n".join(f"{e['id']}: ~{e['price']:.0f} EUR - {e['note'] or e['rule']}" for e in est)) if est else "")
        r += 1
        for child in route["children"]:
            _put(ws, r, child, route=False,
                 est_note=f"CENA SZACUNKOWA (nie z oferty). {child.get('price_note') or child.get('price_rule') or ''}" if child.get("price_estimated") else "")
            r += 1
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(r - 1, 1)}"

    sm = wb.create_sheet("Podsumowanie")
    sm.append(["Auto", vehicle["name"]])
    sm.append(["Tryb pracy", scope_label])
    sm.append(["Wygenerowano", datetime.now().strftime("%d.%m.%Y %H:%M")])
    sm.append(["Użytkownik", user or "—"])
    sm.append([])
    sm.append(["Trasa", "Wariant", "Status", "Zleceń", "Km", "Łącznie (€)", "Koszt razem (€)", "Marża łącznie (€)", "Marża €/km"])
    for c in sm[6]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
    first = sm.max_row + 1
    status = {"draft": "robocza", "active": "w trakcie", "done": "zakończona"}
    for route in routes:
        row = route["row"]
        sm.append([route["code"], route["label"], status.get(route.get("status"), ""), len(route["children"]), row.get("Km"), row.get("Łącznie (€)"),
                   row.get("Koszt razem (€)"), row.get("Marża łącznie (€)"), row.get("Marża €/km")])
    last = sm.max_row
    if last >= first:
        sm.append(["RAZEM", "", "", f"=SUM(D{first}:D{last})", f"=SUM(E{first}:E{last})", f"=SUM(F{first}:F{last})",
                   f"=SUM(G{first}:G{last})", f"=SUM(H{first}:H{last})", None])
        for c in sm[sm.max_row]:
            c.font = Font(bold=True)
    for rr in range(first, sm.max_row + 1):
        for cc, fmt in ((5, "#,##0"), (6, "#,##0.00"), (7, "#,##0.00"), (8, "#,##0.00;[Red]-#,##0.00"), (9, "0.00;[Red]-0.00")):
            sm.cell(row=rr, column=cc).number_format = fmt
    for letter, w in zip("ABCDEFGHI", (26, 24, 12, 9, 10, 14, 16, 18, 12)):
        sm.column_dimensions[letter].width = w

    pd_ = wb.create_sheet("Płatne odcinki")
    pd_.append(["Trasa", "Rodzaj", "Odcinek / opis", "Koszt (€)"])
    for c in pd_[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
    for route in routes:
        for p in route.get("paid_sections", []):
            pd_.append([route["code"], p.get("kind"), p.get("name"), p.get("cost_eur")])
    for letter, w in zip("ABCD", (24, 12, 40, 12)):
        pd_.column_dimensions[letter].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
