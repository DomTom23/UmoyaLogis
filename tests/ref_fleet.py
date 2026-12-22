"""Wzorzec dawnego, sekwencyjnego ``WorkspaceService.fleet`` (każda trasa po kolei, start następnej z arkusza poprzedniej).
Nowa wersja liczy trasy równolegle - ``test_fleet_parallel_matches_sequential_reference`` pilnuje, że wyniki są takie same."""
from datetime import date


def fleet_sequential(svc, ctx, vehicle, scope, owner, selected=None):
    routes = svc.store.list_routes(scope, owner, vehicle["id"])
    out, prev = [], None
    for r in routes:
        vid = (selected or {}).get(r["id"]) or r["active_variant_id"]
        vrow = svc.store.get_variant(vid) if vid else None
        if vrow is None:
            continue
        if prev is None:
            prev = svc.prev_end(ctx, vehicle, routes, r, selected)
        sheet = svc.variant_sheet(ctx, vehicle, routes, r, vrow, prev=prev, selected=selected)
        out.append(sheet)
        if sheet["children"]:
            prev = {"place": sheet["end"]["place"], "date": date.fromisoformat(sheet["end"]["date"]) if sheet["end"]["date"] else None,
                    "start": sheet.get("end_point")}
    return out
