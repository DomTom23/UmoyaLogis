import { displayText } from "./columns";
import { parsePlDate } from "./format";
import type { RouteSheet } from "./types";

const DAY = 86400000;

/** Oś czasu: pasek każdej trasy (od Start/Załadunek do Koniec/Rozładunek) i jej zleceń. */
export function CalendarTab({ routes }: { routes: RouteSheet[] }) {
  const items = routes.flatMap((r) => [
    { id: `r${r.route_id}`, label: r.code, from: parsePlDate(r.row["Start/Załadunek"]) ?? parsePlDate(r.children[0]?.["Start/Załadunek"] ?? null),
      to: parsePlDate(r.row["Koniec/Rozładunek"]), route: true },
    ...r.children.map((c) => ({ id: `r${r.route_id}-${c.order_id}`, label: `${displayText(c["Zleceniodawca"]) || c.order_id}`,
      from: parsePlDate(c["Start/Załadunek"]), to: parsePlDate(c["Koniec/Rozładunek"]), route: false })),
  ]);
  const dated = items.filter((i) => i.from && i.to);
  if (dated.length === 0) return <div className="card"><div className="empty">Brak dat załadunku i rozładunku do pokazania na osi czasu.</div></div>;
  const min = Math.min(...dated.map((i) => i.from!.getTime())) - DAY;
  const max = Math.max(...dated.map((i) => i.to!.getTime())) + 2 * DAY;
  const days = Math.round((max - min) / DAY);
  return (
    <div className="card">
      <div className="cal">
        <div className="cal-head"><div className="cal-label" />
          <div className="cal-days" style={{ gridTemplateColumns: `repeat(${days}, minmax(34px, 1fr))` }}>
            {Array.from({ length: days }, (_, i) => {
              const d = new Date(min + i * DAY);
              return <div key={i} className={d.getDay() === 0 || d.getDay() === 6 ? "wk" : ""}>{d.getDate()}.{String(d.getMonth() + 1).padStart(2, "0")}</div>;
            })}
          </div>
        </div>
        {items.map((it) => (
          <div key={it.id} className={`cal-row ${it.route ? "route" : ""}`}>
            <div className="cal-label" title={it.label}><span>{it.label}</span></div>
            <div className="cal-days" style={{ gridTemplateColumns: `repeat(${days}, minmax(34px, 1fr))`, "--n": days } as React.CSSProperties}>
              {it.from && it.to && <div className={`bar ${it.route ? "r" : "o"}`}
                style={{ gridColumn: `${Math.round((it.from.getTime() - min) / DAY) + 1} / ${Math.round((it.to.getTime() - min) / DAY) + 2}` }} />}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
