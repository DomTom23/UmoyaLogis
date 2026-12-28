import { Suspense, lazy, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, RefreshCw, Save, Search, Send, Trash2 } from "lucide-react";
import { ApiError, simApi } from "../api";
import { fmtDec1, fmtInt, heavyTitle, plural } from "../format";
import { PlaceEditor } from "../PlaceEditor";
import { NumCell, TextCell } from "./cells";
import type { ViaEvent } from "../viaDrag";
import { FIXED_LABEL, fixedState } from "./fixed";
import { Mod } from "./Mod";
import { STATUS_HELP, StatusSelect, statusOf, type OrderStatus } from "./status";
import type { SimOrder, SimStop, SimVariant, Via, VariantDetail as Detail } from "./types";
import { CHECKS, checkName, CheckBadges, checksOf } from "../checks";

const SimMap = lazy(() => import("./SimMap").then((m) => ({ default: m.SimMap })));

const KIND: Record<SimStop["kind"], string> = { L: "▲", U: "▼", S: "●", W: "◆", R: "⌂" };
const eur = (v: number) => `${fmtInt(v)} EUR`;
const pl1 = (v: number) => fmtDec1(v);
type Notify = (level: "ok" | "warn" | "err", text: string) => void;
type Cell = string | number | null;

function Chain({ stops }: { stops: SimStop[] }) {
  return (
    <div className="chain" aria-label="Kolejność punktów">
      {stops.map((s, i) => (
        <span key={i} className={`stop k-${s.kind}`} title={`${s.country} ${s.postal} ${s.city}`}>
          <i>{KIND[s.kind]}</i>{s.kind === "S" ? "Start" : s.kind === "R" ? "Powrót" : s.order_id}<small>{s.country} {s.postal}</small>
          {i < stops.length - 1 && <ArrowRight size={12} className="arr" />}
        </span>
      ))}
    </div>
  );
}

const text = (v: Cell): string => (v === null || v === undefined ? "—" : String(v));
const allDash = (rows: Record<string, Cell>[], col: string) => rows.every((r) => text(r[col]) === "—");

type StopRef = { kind: SimStop["kind"]; order_id: string };

/**
 * Tabela „krok po kroku”: kolumny z serwera (zależą od okien czasowych), bez kolumny zleceniodawcy, gdy nikt go nie podał. Numer kroku jest ten sam co na pinezce mapy.
 * Wiersze załadunków, rozładunków i punktów dodatkowych można przeciągać za uchwyt ⠿ (albo strzałkami ▲▼) - to ręczna kolejność przystanków wariantu (start zostaje pierwszy, powrót ostatni);
 * zleceniodawcę, miejsce i datę oraz LDM i wagę zlecenia poprawia się wprost w komórkach (zapis idzie do jednej bazy zleceń, wyniki liczą się od nowa).
 */
function StepsTable({ rows, meta, orders, onReorder, onEditOrder, onEditMany }: {
  rows: Record<string, Cell>[]; meta: StopRef[]; orders: Map<string, SimOrder>; onReorder: (stops: StopRef[]) => Promise<string>; onEditOrder: EditFn; onEditMany: EditManyFn;
}) {
  const fromRef = useRef<number | null>(null);
  const [dragging, setDragging] = useState<number | null>(null);
  const [mark, setMark] = useState<{ i: number; after: boolean } | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  if (!rows.length) return <div className="empty">Brak kroków.</div>;
  const cols = Object.keys(rows[0]!).filter((c) => !(c === "Zleceniodawca" && allDash(rows, c)));
  const help: Record<string, string> = {
    Krok: "S = start pojazdu, R = powrót; kolejne punkty trasy mają numery 1, 2, 3… - takie same jak na pinezkach mapy.", Okno: "Okno załadunku/rozładunku z oferty.",
    "Na naczepie po": "Zajęte miejsce i masa po tej operacji.", "Do następnego": "Odcinek po drogach do kolejnego punktu.", Ładunek: "Ile ładunku zlecenia jest brane lub zostawiane w tym punkcie (do poprawienia).",
  };
  const ok = meta.length === rows.length;                                           // metadane przystanków dochodzą razem z tabelą
  const canMove = (i: number) => ok && ["L", "U", "W"].includes(meta[i]!.kind);
  const lo = ok ? meta.findIndex((m) => m.kind !== "S") : 0, hi = ok ? meta.length - 1 - (meta[meta.length - 1]!.kind === "R" ? 1 : 0) : 0;
  const move = async (i: number, to: number) => {
    if (!ok || to === i || to < lo || to > hi) return;
    const next = meta.slice();
    const [x] = next.splice(i, 1);
    next.splice(to, 0, x!);
    setBusy(true); setErr("");
    try { const m = await onReorder(next.map((n) => ({ kind: n.kind, order_id: n.order_id }))); if (m) setErr(m); } finally { setBusy(false); }
  };
  const end = () => { fromRef.current = null; setDragging(null); setMark(null); };
  const dropOn = (i: number, after: boolean) => {
    const f = fromRef.current;
    end();
    if (f === null) return;
    let to = after ? i + 1 : i;
    if (f < to) to -= 1;
    void move(f, to);
  };
  return (
    <div className="table-scroll detail-scroll">
      <table className="mini steps">
        <thead><tr><th className="grip-h" title="Przeciągnij wiersz (⠿) albo użyj strzałek, żeby zmienić kolejność punktów."> </th>{cols.map((c) => <th key={c} title={help[c]} className={c.includes("(km)") ? "r" : ""}>{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => {
          const m = ok ? meta[i]! : null;
          const oid = m?.order_id ?? "";
          const o = m && (m.kind === "L" || m.kind === "U") ? orders.get(oid) : undefined;                // własne i posiadane (P…, O…) nie są zleceniami z giełdy
          const side = m?.kind === "L" ? "start" : "end";
          const n = text(r["Krok"]);
          return (
            <tr key={i} className={`${dragging === i ? "dragging" : ""} ${mark?.i === i ? (mark.after ? "drop-after" : "drop-before") : ""}`}
                onDragOver={(e) => { if (fromRef.current === null || fromRef.current === i || i < lo || i > hi) return; e.preventDefault(); const b = e.currentTarget.getBoundingClientRect(); setMark({ i, after: e.clientY > b.top + b.height / 2 }); }}
                onDrop={(e) => { e.preventDefault(); if (mark && mark.i === i) dropOn(i, mark.after); else end(); }}>
              <td className="grip-cell">{canMove(i) && <>
                <span className="grip" draggable aria-label={`Przeciągnij krok ${n}`} title="Przeciągnij, żeby zmienić kolejność punktów"
                      onDragStart={(e) => { e.dataTransfer.setData("text/plain", `krok ${n}`); e.dataTransfer.effectAllowed = "move"; const tr = e.currentTarget.closest("tr"); if (tr) e.dataTransfer.setDragImage(tr, 12, 12); fromRef.current = i; setTimeout(() => setDragging(i), 0); }}
                      onDragEnd={end}>⠿</span>
                <button className="mv" disabled={busy || i - 1 < lo} aria-label={`Krok ${n} wyżej`} title="Przesuń wyżej" onClick={() => void move(i, i - 1)}>▲</button>
                <button className="mv" disabled={busy || i + 1 > hi} aria-label={`Krok ${n} niżej`} title="Przesuń niżej" onClick={() => void move(i, i + 1)}>▼</button></>}</td>
              {cols.map((c) => {
                const raw = text(r[c]);
                const v = ["Ładunek", "Na naczepie po", "Do następnego", "Status"].includes(c) ? raw.replace(/(\d)\.(\d)/g, "$1,$2") : raw;      // liczby po polsku (przecinek), daty dd.mm zostają
                let cell: ReactNode = v;
                if (c === "Operacja" && /^(🟢|🔴)/u.test(v)) { const x = v.replace(/^(🟢|🔴)\s*/u, ""); cell = <><span className={`op-ar ${m?.kind ?? ""}`}>{x.slice(0, 1)}</span>{x.slice(1)}</>; }      // kolor niesie strzałka, jak na mapie
                if (c === "Przyjazd" && /^\S+ \S+$/.test(v)) { const [a, b] = v.split(" "); cell = <>{a}<br />{b}</>; }
                if (["Na naczepie po", "Do następnego"].includes(c) && v.includes(" · ")) cell = v.split(" · ").map((x, k) => <div key={k}>{x}</div>);      // jedna liczba w wierszu - tabela mieści się bez przewijania
                if (c === "Okno" && v.includes(" – ")) { const [a, b] = v.split(" – "); cell = <>{a} –<br />{b}</>; }
                if (c === "Zlecenie" && o) cell = <>{v}<div><CheckBadges items={checksOf(o)} /></div></>;
                if (o) {
                  if (c === "Zleceniodawca") cell = <TextCell value={raw === "—" ? "" : raw} label={`Krok ${n} ${oid}: zleceniodawca`} onCommit={(x) => onEditOrder(oid, "client", x)} />;
                  else if (c === "Miejsce") cell = <PlaceDate o={o} side={side} onEdit={onEditOrder} onEditMany={onEditMany} labels={{ place: `Krok ${n} ${oid}: miejsce`, date: `Krok ${n} ${oid}: data` }} />;
                  else if (c === "Ładunek") cell = <span className="load-cell"><NumCell value={Number(o.ldm)} label={`Krok ${n} ${oid}: LDM`} onCommit={(x) => onEditOrder(oid, "ldm", x)} /><i>LDM</i><NumCell value={Number(o.weight_t)} label={`Krok ${n} ${oid}: tony`} onCommit={(x) => onEditOrder(oid, "weight_t", x)} /><i>t</i></span>;
                }
                return <td key={c} className={`${c === "Status" ? "st-cell" : c === "Okno" ? "win-cell" : ""} ${c === "Krok" || c === "Zlecenie" ? "strong" : ""} ${c.includes("(km)") ? "r" : ""} ${c === "Status" && v.includes("⚠") ? "neg" : ""}`}>{cell}</td>;
              })}
            </tr>
          );
        })}</tbody>
      </table>
      {err && <div className="alert warn" role="alert">{err}</div>}
    </div>
  );
}

type EditFn = (id: string, field: string, value: number | string | null) => void;
type EditManyFn = (id: string, patch: Record<string, string | number | null>) => void;

/** Miejsce załadunku / rozładunku zlecenia do poprawienia w komórce (kraj, kod, miejscowość) razem z datą; zapis idzie do jednej bazy zleceń i przelicza wyniki. */
function PlaceDate({ o, side, onEdit, onEditMany, labels }: { o: SimOrder; side: "start" | "end"; onEdit: EditFn; onEditMany: EditManyFn; labels?: { place: string; date: string } }) {
  const v = { country: String(o[`${side}_country`] ?? ""), postal: String(o[`${side}_postal`] ?? ""), city: String(o[`${side}_city`] ?? "") };
  const dateKey = side === "start" ? "load_date" : "unload_date";
  const name = side === "start" ? "Załadunek" : "Rozładunek";
  return (
    <div className="place-date">
      <PlaceEditor label={labels?.place ?? `${name} ${o.id}`} value={v} onSave={(p) => onEditMany(o.id, { [`${side}_country`]: p.country, [`${side}_postal`]: p.postal, [`${side}_city`]: p.city })}>
        <span className="chip-place"><b>{v.country}</b><span>{v.postal}{v.city ? ` ${v.city}` : ""}</span></span>
      </PlaceEditor>
      <input type="date" value={String(o[dateKey] ?? "").slice(0, 10)} aria-label={labels?.date ?? `${side === "start" ? "Data załadunku" : "Data rozładunku"} ${o.id}`} onChange={(e) => onEdit(o.id, dateKey, e.target.value || null)} />
    </div>
  );
}

/** Kolumny tabeli „Zlecenia w wariancie”, które można poprawić (kolumna -> pole zlecenia); zapis idzie do jednej bazy zleceń. */
const EDIT_COL: Record<string, string> = { Zleceniodawca: "client", LDM: "ldm", "Waga (t)": "weight_t", "Cena (EUR)": "price_eur", Km: "distance_km" };

/** Zlecenia wariantu z kolumną „Kody do wyszukania”; jasna czerwień: ciężka oferta, zamienione LDM/waga albo rozładunek przed załadunkiem. */
function OrdersTable({ rows, flags, tpl, orders, onEditOrder, onEditMany }: { rows: Record<string, Cell>[]; flags: Record<string, string[]>; tpl: number; orders: Map<string, SimOrder>; onEditOrder: EditFn; onEditMany: EditManyFn }) {
  if (!rows.length) return <div className="empty">Brak zleceń.</div>;
  const cols = Object.keys(rows[0]!).filter((c) => !(c === "Zleceniodawca" && allDash(rows, c)));
  const help: Record<string, string> = {
    "Kody do wyszukania": "Pozwala znaleźć ofertę na giełdzie bez nazwy zleceniodawcy (pomagają też LDM, waga i cena).",
    Km: "Własny dystans zlecenia (z oferty albo szacowany: linia prosta × 1,3) - nie długość trasy wariantu.", "EUR/km": "Cena zlecenia / jego własny dystans.",
    "EUR/LDM": "Cena zlecenia / jego LDM (każde zlecenie osobno).", "t/LDM": `Waga / LDM. Jasna czerwień = więcej niż norma z ustawień (${String(tpl).replace(".", ",")}); taka oferta nie jest wykluczana, tylko oznaczona.`,
    "Też na": "Ta sama oferta na drugiej giełdzie (wykluczona jako duplikat, np. Trans.eu przy ofercie z Timocom).",
  };
  const num = new Set(["LDM", "Waga (t)", "Cena (EUR)", "Km", "EUR/km", "EUR/LDM", "t/LDM"]);
  const fmt = (c: string, v: Cell) => (v === null ? "—" : typeof v === "number" ? (c === "EUR/km" || c === "t/LDM" ? v.toFixed(2).replace(".", ",") : c === "LDM" || c === "Waga (t)" ? pl1(v) : fmtInt(v)) : v);
  return (
    <div className="table-scroll detail-scroll"><table className="mini orders-tab">
      <thead><tr>{cols.map((c) => <th key={c} title={help[c]} className={num.has(c) ? "r" : ""}>{c}</th>)}</tr></thead>
      <tbody>{rows.map((r) => {
        const f = flags[String(r["Zlecenie"])] ?? [];
        const heavy = f.includes("heavy") || f.includes("swapped");
        return (
          <tr key={String(r["Zlecenie"])}>{cols.map((c) => {
            const cls = [c === "Zlecenie" ? "strong" : "", num.has(c) ? "r" : "", heavy && (c === "LDM" || c === "Waga (t)" || c === "t/LDM") ? "heavy-cell" : "",
                         f.includes("date_issue") && (c.includes("Załadunek") || c.includes("Rozładunek")) ? "warn-cell" : "", c === "Cena z" && r[c] === "szacunek" ? "est-cell" : ""].filter(Boolean).join(" ");
            const oid = String(r["Zlecenie"]), field = EDIT_COL[c];
            const canEdit = !!field && orders.has(oid);      // własne ładunki i posiadane (W…, O…) nie są zleceniami z giełdy
            const side = c.includes("Załadunek") ? "start" : c.includes("Rozładunek") ? "end" : null;
            const cell = side && orders.has(oid) ? <PlaceDate o={orders.get(oid)!} side={side} onEdit={onEditOrder} onEditMany={onEditMany} />
              : !canEdit ? fmt(c, r[c] ?? null)
              : c === "Zleceniodawca" ? <TextCell value={r[c] === "—" ? "" : String(r[c] ?? "")} label={`Zleceniodawca ${oid}`} onCommit={(x) => onEditOrder(oid, field!, x)} />
              : <NumCell value={typeof r[c] === "number" ? (r[c] as number) : null} label={`${c} ${oid}`} onCommit={(x) => onEditOrder(oid, field!, x)} />;
            const marks = c === "Zlecenie" ? checksOf(orders.get(oid)) : [];
            return <td key={c} className={cls} title={heavy && c === "t/LDM" ? heavyTitle(Number(r["Waga (t)"]), Number(r["LDM"])) : undefined}>{cell}<CheckBadges items={marks} /></td>;
          })}</tr>
        );
      })}</tbody>
    </table></div>
  );
}

/**
 * Edycja składu wariantu: 📌 = zlecenie obowiązkowe w każdym wariancie (zmianę wprowadza „Ponów obliczenia”), „Usuń” i „Dodaj” zmieniają skład tego wariantu
 * (trasa, koszty i zysk liczą się od razu, ranking nie jest przestawiany do czasu „Ponów obliczenia”). Wariant zmieniony ręcznie ma ✏️ i zostaje w rankingu.
 */
function VariantEditor({ rows, mandatory, fixed, fixedApplied, checked, onStatus, others, onSave, orders, onEditOrder, onEditMany }: {
  rows: Record<string, Cell>[]; mandatory: string[]; fixed: string[]; fixedApplied: string[]; checked: string[]; onStatus: (ids: string[], st: OrderStatus) => void;
  others: SimOrder[]; onSave: (ids: string[]) => Promise<string>; orders: Map<string, SimOrder>; onEditOrder: EditFn; onEditMany: EditManyFn;
}) {
  const ids = rows.map((r) => String(r["Zlecenie"]));
  const [drop, setDrop] = useState<Set<string>>(new Set());
  const [add, setAdd] = useState<string[]>([]);
  const [pick, setPick] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const mand = new Set(mandatory);
  const free = others.filter((o) => !ids.includes(o.id) && !add.includes(o.id));
  const fixedFree = free.filter((o) => fixed.includes(o.id));                 // zafixowane, których ten wariant jeszcze nie ma: lista „do wdrożenia”
  const rest = free.filter((o) => !fixed.includes(o.id));
  const label = (o: SimOrder) => `${o.id} · ${o.client || "—"} · ${o.start_country} ${o.start_postal} → ${o.end_country} ${o.end_postal} · ${fmtInt(o.price_used_eur ?? o.price_eur)} EUR`;
  const save = async () => {
    if (ids.filter((i) => drop.has(i)).some((i) => mand.has(i))) { setErr("Własnych i posiadanych zleceń nie można usunąć z wariantu - są obowiązkowe (usuń je w „Start i punkty dodatkowe”)."); return; }
    if (ids.filter((i) => drop.has(i)).some((i) => fixed.includes(i))) { setErr("Zlecenie ze statusem Fix jest obowiązkowe: najpierw zmień jego status (na „— brak” albo „Sprawdzone”), potem je usuń."); return; }
    setBusy(true); setErr("");
    try {
      const msg = await onSave([...ids.filter((i) => !drop.has(i)), ...add]);
      if (msg) setErr(msg); else { setDrop(new Set()); setAdd([]); }
    } finally { setBusy(false); }
  };
  return (
    <div className="variant-editor">
      <p className="small muted"><b>Status</b> z listy działa od razu: 📌 <b>Fix (w realizacji)</b> = zlecenie jedzie w każdym wariancie (ranking liczy się od nowa), nie da się go usunąć z wariantu i wygrywa duplikat;
        ✓ <b>Sprawdzone</b> = oferta potwierdzona (wygrywa duplikat, ranking pokazuje, ile zleceń wariantu jest sprawdzonych). <b>Usuń</b> i <b>Dodaj</b> zmieniają skład tego wariantu: trasa, koszty i zysk liczą się od razu,
        a ranking nie jest przestawiany, dopóki nie klikniesz „Ponów obliczenia”. Wariant zmieniony ręcznie ma ✏️ i zostaje w rankingu. Lista „Dodaj” zaczyna się od zleceń Fix, których ten wariant jeszcze nie ma.</p>
      <div className="table-scroll detail-scroll"><table className="mini">
        <thead><tr><th title={STATUS_HELP}>Status</th><th title="Zaznacz i kliknij „Zapisz zmiany w wariancie”.">Usuń</th>
          <th>Zlecenie</th><th>Zleceniodawca</th><th>🟢▲ Załadunek</th><th>🔴▼ Rozładunek</th><th className="r">LDM</th><th className="r">Waga (t)</th><th className="r">Cena (EUR)</th></tr></thead>
        <tbody>{rows.map((r) => {
          const id = String(r["Zlecenie"]);
          const st = fixedState(id, fixed, fixedApplied);
          return (
            <tr key={id}>
              <td className="fixed-cell"><StatusSelect id={id} value={statusOf(id, fixed, checked)} locked={mand.has(id)} onChange={(i, v) => onStatus([i], v)} />
                {mand.has(id) ? <span className="badge fixed own">obowiązkowe</span> : st && st !== "applied" && <span className={`badge fixed ${st}`} title={FIXED_LABEL[st]}>{st === "release" ? "do zwolnienia" : "czeka na ponowienie"}</span>}</td>
              <td><input type="checkbox" checked={drop.has(id)} aria-label={`Usuń ${id} z wariantu`} onChange={(e) => setDrop((d) => { const n = new Set(d); if (e.target.checked) n.add(id); else n.delete(id); return n; })} /></td>
              <td className="strong">{id}<CheckBadges items={checksOf(orders.get(id))} /></td>
              {(() => {
                const o = orders.get(id);                                                   // własne ładunki i posiadane (P…, O…) nie są zleceniami z giełdy - bez edycji
                const nm = (c: string, field: string, fmt: (n: number) => string) => {
                  const v = typeof r[c] === "number" ? (r[c] as number) : null;
                  return <td className="r">{o ? <NumCell value={v} label={`${c} ${id}`} onCommit={(x) => onEditOrder(id, field, x)} /> : v === null ? "—" : fmt(v)}</td>;
                };
                return <>
                  <td>{o ? <TextCell value={r["Zleceniodawca"] === "—" ? "" : String(r["Zleceniodawca"] ?? "")} label={`Zleceniodawca ${id}`} onCommit={(x) => onEditOrder(id, "client", x)} /> : text(r["Zleceniodawca"])}</td>
                  <td>{o ? <PlaceDate o={o} side="start" onEdit={onEditOrder} onEditMany={onEditMany} /> : text(r["Kody do wyszukania"]).split("→")[0]}</td>
                  <td>{o ? <PlaceDate o={o} side="end" onEdit={onEditOrder} onEditMany={onEditMany} /> : text(r["Kody do wyszukania"]).split("→")[1] ?? "—"}</td>
                  {nm("LDM", "ldm", pl1)}{nm("Waga (t)", "weight_t", pl1)}{nm("Cena (EUR)", "price_eur", fmtInt)}
                </>;
              })()}
            </tr>
          );
        })}</tbody>
      </table></div>
      <div className="sim-actions nopad editor-add">
        <label className="field">➕ Dodaj zlecenia z wyszukiwania do tego wariantu
          <select value={pick} onChange={(e) => { const v = e.target.value; if (v) { setAdd((a) => [...a, v]); setPick(""); } }} aria-label="Dodaj zlecenie do wariantu">
            <option value="">— wybierz zlecenie —</option>
            {fixedFree.length > 0 && <optgroup label={`📌 Zafixowane - do wdrożenia (${fixedFree.length})`}>{fixedFree.map((o) => <option key={o.id} value={o.id}>{`📌 ${label(o)}`}</option>)}</optgroup>}
            <optgroup label="Pozostałe zlecenia z wyszukiwania">{rest.map((o) => <option key={o.id} value={o.id}>{label(o)}</option>)}</optgroup>
          </select></label>
        {fixedFree.length > 0 && <button className="btn" onClick={() => setAdd((a) => [...a, ...fixedFree.map((o) => o.id)])} title="Dokłada do wariantu wszystkie zafixowane zlecenia, których jeszcze w nim nie ma (limit naczepy sprawdzi „Zapisz zmiany”)."
                                          aria-label="Wdróż zafixowane">📌 Wdróż zafixowane ({fixedFree.length})</button>}
        {add.map((id) => <span key={id} className={`chip-add ${fixed.includes(id) ? "fixed" : ""}`}>{fixed.includes(id) ? "📌 " : ""}{id} <button className="link-btn" onClick={() => setAdd((a) => a.filter((x) => x !== id))} aria-label={`Nie dodawaj ${id}`}>×</button></span>)}
        <button className="btn primary" disabled={busy || (!drop.size && !add.length)} onClick={() => void save()}
                title="Układa trasę dla nowego składu (limit naczepy i okna czasowe obowiązują), przelicza koszty i zapisuje zmianę na stałe."><Save size={15} /> Zapisz zmiany w wariancie</button>
      </div>
      {err && <div className="alert warn" role="alert">{err}</div>}
    </div>
  );
}

/** Szczegóły wybranego wariantu: trasa na mapie (z edycją przebiegu), koszty, harmonogram, przeprawy, krok po kroku i zlecenia. */
export function VariantDetail({ v, aid, kind, orders, all, mandatory, fixed, fixedApplied, checked, onStatus, vias, onVias, onBan, onBanWithOrders, onRemoveOrders, onSend, onTranseu, onEdit, onReorder, onEditOrder, onEditMany, onSelectRank, notify, tpl }: {
  v: SimVariant; aid: string; kind: "ltl" | "ftl"; orders: SimOrder[]; all: SimOrder[]; mandatory: string[]; fixed: string[]; fixedApplied: string[]; checked: string[]; onStatus: (ids: string[], st: OrderStatus) => void;
  vias: Via[]; onVias: (vias: Via[]) => void; onBan: () => void; onBanWithOrders: (ids: string[]) => void; onRemoveOrders: (ids: string[]) => void; onSend: () => void;
  onTranseu: (orders: SimOrder[]) => void; onEdit: (ids: string[]) => Promise<string>; onReorder: (stops: StopRef[]) => Promise<string>; onEditOrder: EditFn; onEditMany: EditManyFn; onSelectRank?: (rank: number) => void; notify: Notify; tpl: number;
}) {
  const qc = useQueryClient();
  const [showGhosts, setShowGhosts] = useState(true);
  const [busy, setBusy] = useState(false);
  const [pickRemove, setPickRemove] = useState<Set<string>>(new Set());
  const viasKey = JSON.stringify(vias);
  const detail = useQuery({ queryKey: ["sim-detail", aid, kind, v.key, viasKey], queryFn: () => simApi.detail(aid, kind, v.key, vias), staleTime: Infinity, retry: 0 });
  const ghosts = useQuery({ queryKey: ["sim-ghosts", aid, kind, v.key], queryFn: () => simApi.ghosts(aid, kind, v.key), staleTime: Infinity, enabled: showGhosts });
  const d: Detail | undefined = detail.data;
  // analiza wygasła na serwerze (restart, nowsza analiza): przeliczamy dane od nowa zamiast zostawiać błąd w widoku
  useEffect(() => { if (detail.error instanceof ApiError && detail.error.status === 410) qc.invalidateQueries({ queryKey: ["sim-analyze"] }); }, [detail.error, qc]);
  const rows = v.order_ids.map((id) => orders.find((o) => o.id === id)).filter(Boolean) as SimOrder[];
  const k = d?.kpis;
  const removable = v.order_ids.filter((i) => !mandatory.includes(i));
  const byId = useMemo(() => new Map(orders.map((o) => [o.id, o])), [orders]);

  // zmiana punktów pośrednich na mapie: serwer liczy nową trasę i oddaje komplet szczegółów, które od razu wchodzą do pamięci zapytań
  const run = async (fn: () => Promise<Detail>) => {
    setBusy(true);
    try {
      const nd = await fn();
      qc.setQueryData(["sim-detail", aid, kind, v.key, JSON.stringify(nd.vias)], nd);
      onVias(nd.vias);
    } catch (e) { notify("err", e instanceof ApiError ? e.message : String(e)); } finally { setBusy(false); }
  };
  const onVia = (ev: ViaEvent) => void run(() => simApi.detail(aid, kind, v.key, vias, ev));
  const recalc = () => void run(() => simApi.detail(aid, kind, v.key, vias, undefined, true));
  const sch = d?.schedule;

  return (
    <div className="sim-detail vd">
      <section className="card vmod vd-head" data-mod="naglowek" aria-label="Nagłówek wariantu">
      <div className="card-head">
        <div><h3 className="h3">Wariant #{v.rank}{v.manual ? " ✏️" : ""}: {v.order_ids.join(" + ")}</h3><p className="small muted">{v.clients.join(", ") || "—"}</p></div>
        <div className="toolbar">
          <button className="btn" onClick={() => onTranseu(rows)} title="Kryteria zleceń tego wariantu do skopiowania i wklejenia w wyszukiwarkę Trans.eu"><Search size={15} /> Znajdź na Trans.eu</button>
          <button className="btn primary" onClick={onSend}><Send size={15} /> Wyślij do Kalkulatora</button>
        </div>
      </div>
      <details className="remove-box">
        <summary>🗑️ Usuń zlecenia lub ten wariant z wyszukiwania</summary>
        <p className="small muted">Usunięcie przelicza wszystkie warianty od nowa na zmniejszonej liście zleceń (na miejsce usuniętych wchodzą kolejne). Możesz to cofnąć w sekcji „Usunięte z wyszukiwania” nad tabelą.</p>
        <div className="remove-list">{removable.map((id) => (
          <label key={id} className="sim-check"><input type="checkbox" checked={pickRemove.has(id)} onChange={(e) => setPickRemove((s) => { const n = new Set(s); if (e.target.checked) n.add(id); else n.delete(id); return n; })} />
            <span>{id} · {byId.get(id)?.client || "—"}</span></label>))}</div>
        <div className="sim-actions nopad">
          <button className="btn" disabled={!pickRemove.size} onClick={() => { onRemoveOrders([...pickRemove]); setPickRemove(new Set()); }} title="Zlecenia znikną ze wszystkich wariantów (np. oferta już nieaktualna)."><Trash2 size={15} /> Usuń zaznaczone zlecenia ({pickRemove.size})</button>
          <button className="btn" onClick={onBan} title="Ukrywa tę kombinację zleceń; same zlecenia zostają dostępne w innych wariantach."><Trash2 size={15} /> Usuń tylko ten wariant</button>
          <button className="btn" disabled={!removable.length} onClick={() => onBanWithOrders(removable)} title="Usuwa wszystkie zlecenia tego wariantu - znikną też z innych wariantów, które ich używają."><Trash2 size={15} /> Usuń wariant razem ze zleceniami</button>
        </div>
      </details>
      </section>
      <div className="vd-top">
        <Mod id="mapa" title="Mapa trasy" className="vd-map">
        <p className="small muted">Przeciągnij fragment niebieskiej linii na inną drogę, aby zmienić przebieg trasy (koszty przeliczą się od razu). Punkt pośredni przesuniesz przeciągnięciem, a usuniesz dwuklikiem lub prawym przyciskiem myszy. Szare linie z numerami to pozostałe warianty z tabeli.</p>
        {detail.isLoading && <div className="empty">Wyznaczanie trasy po drogach…</div>}
        {detail.isError && <div className="alert warn">Nie udało się pobrać szczegółów wariantu: {detail.error instanceof Error ? detail.error.message : String(detail.error)}</div>}
        {d && <Suspense fallback={<div className="empty">Ładowanie mapy…</div>}>
          <SimMap data={d.map} ghosts={showGhosts ? ghosts.data?.ghosts ?? [] : []} vias={d.vias} onVia={onVia} onGhost={onSelectRank} busy={busy || detail.isFetching} fitToken={`${aid}-${kind}-${v.key}`} />
        </Suspense>}
        <div className="sim-actions nopad map-actions">
          <label className="sim-check map-opt"><input type="checkbox" checked={showGhosts} onChange={(e) => setShowGhosts(e.target.checked)} />
            <span>Pokaż pozostałe warianty z rankingu (szare, podpisane numerem #)</span></label>
          {ghosts.data && showGhosts && v.rank > 0 && <span className="small muted">Szare linie z numerami: {ghosts.data.ghosts.length} z pozostałych wariantów z tabeli.</span>}
          <button className="btn-sm" disabled={!vias.length || busy} onClick={() => onVia({ action: "reset" })}>Usuń punkty pośrednie ({vias.length})</button>
          <button className="btn-sm" disabled={busy} onClick={recalc} title="Liczy trasę od nowa z pominięciem pamięci podręcznej (np. po chwilowej awarii serwera tras)."><RefreshCw size={12} /> Przelicz trasę ponownie</button>
        </div>
        {vias.length > 0 && <div className="small muted">Punkty pośrednie: {vias.length}. Koszty zostały przeliczone dla zmienionej trasy.</div>}
        </Mod>
        <div className="vd-side">
          <Mod id="kpi" title="Wskaźniki wariantu">
      <div className="sim-cards">
        <div className={`kpi profit ${(k?.profit ?? v.profit) < 0 ? "negative" : ""}`} title="Przychód minus koszty operacyjne."><span>Zysk</span><b className={(k?.profit ?? v.profit) < 0 ? "neg" : ""}>{eur(k?.profit ?? v.profit)}</b>
          <em><span className={(k?.profit_per_day ?? v.profit_per_day) < 0 ? "neg" : ""}>{eur(k?.profit_per_day ?? v.profit_per_day)} / dzień</span>
            {v.profit_firm != null && <> · <span className={`kpi-sub ${v.profit_firm < 0 ? "neg" : ""}`} title="Zysk po odjęciu przychodu z cen szacunkowych: tylko ceny z ofert">bez cen szac. {eur(v.profit_firm)}</span></>}</em></div>
        <div className="kpi" title="Suma cen wszystkich zleceń w wariancie."><span>Przychód</span><b>{eur(k?.revenue ?? v.revenue)}</b><em>{fmtDec1(k && k.total_km ? k.revenue / k.total_km : v.eur_per_km)} EUR/km</em></div>
        <div className="kpi" title="Paliwo + myto + praca (dni × koszt dnia) + opłaty za przeprawy."><span>Koszty</span><b>{eur(k?.total ?? v.cost)}</b>
          <em>{[`paliwo ${fmtInt(k?.fuel ?? v.fuel ?? null)}`, `myto ${fmtInt(k?.tolls ?? v.tolls ?? null)}`, `praca ${fmtInt(k?.labor ?? v.labor ?? null)}`].join(" · ")}</em></div>
        <div className="kpi" title="Pełne: z ładunkiem. Puste: między rozładunkiem a kolejnym załadunkiem. Pod spodem suma kilometrów trasy."><span>Km pełne / puste</span>
          <b>{fmtInt(k ? k.loaded_km : v.km - v.empty_km)} / {fmtInt(k?.empty_km ?? v.empty_km)}</b><em>razem {fmtInt(k?.total_km ?? v.km)} km</em></div>
        <div className="kpi" title="Dni pracy wg zasad czasu pracy kierowcy (jazda 9/10 h, przerwy, doba 13 h) i odpoczynek tygodniowy."><span>Czas</span><b>{fmtDec1(k?.route_days ?? v.days)} dnia</b><em>{k ? `jazda ${fmtDec1(k.drive_h)} h` : v.end ? `koniec ${v.end}` : " "}</em></div>
        <div className="kpi" title="Harmonogram z oknami czasowymi ofert, limitami jazdy i odpoczynkami."><span>Terminy</span>
          <b className={(sch ? sch.feasible : v.feasible) ? "pos" : "neg"}>{(sch ? sch.feasible : v.feasible) ? "✓ w oknach" : `⚠ +${fmtDec1(sch?.max_late_h ?? 0)} h`}</b>
          <em>{sch ? `${fmtDec1(sch.total_h / 24)} dnia od wyjazdu` : " "}</em></div>
      </div>
          </Mod>
          <Mod id="trasa" title="Trasa i harmonogram">
        <Chain stops={v.stops} />
        {sch && <div className="small muted" data-testid="schedule-line">Harmonogram: wyjazd {sch.start} → koniec {sch.end} (czekanie na okna {fmtInt(sch.wait_h)} h, odpoczynki {fmtInt(sch.rest_h)} h).{sch.auto_start ? " Wyjazd automatyczny: pojazd rusza tak, żeby zdążyć na początek pierwszego okna." : ""}</div>}
        {k && <div className="small muted">Koszty: paliwo {eur(k.fuel)} + myto {eur(k.tolls)} + praca {eur(k.labor)}{k.fees ? ` + przeprawy ${eur(k.fees)}` : ""}{k.idle_cost ? ` + czekanie ${eur(k.idle_cost)} (${k.idle_days} dni ponad dni pracy)` : ""}
          {" "}({fmtDec1(k.days)} dnia × {fmtInt(k.day_cost)} EUR; {String(k.handling_h).replace(".", ",")} h na każdy załadunek i rozładunek). Naczepa: maks. {fmtDec1(k.peak_ldm)} LDM, {fmtDec1(k.peak_weight_t)} t.</div>}
          </Mod>
          <Mod id="alerty" title="Ostrzeżenia i przeprawy">
        {!!d?.checks?.length && (
          <div className="alert warn check-alert" role="alert">⚠ <b>Do sprawdzenia przez spedytora przed przyjęciem:</b>
            <ul className="est-rules">{d.checks.map((c) => <li key={`${c.code}-${c.id}`}><b>{c.id || "Cały wariant"}</b> - {checkName(c.code)}: {c.why}<div className="small">{CHECKS[c.code].advice}{c.code === "oversize" ? ` Opis: ${String(byId.get(c.id ?? "")?.description ?? "")}` : ""}</div></li>)}</ul></div>
        )}
        {d?.late.length ? <div className="alert warn" role="alert">⏰ Ten wariant nie mieści się w oknach czasowych: {d.late.join("; ")}. Zmień datę wyjazdu, tolerancję spóźnienia albo wybierz inny wariant.</div> : null}
        {d && d.route.notes.length > 0 && <div className="alert info">Trasę wyznaczono po uproszczeniu zapytania ({d.route.notes.join("; ")}) - sprawdź przebieg na mapie.</div>}
        {d && d.crossings.map((c) => c.kind === "channel_tunnel" || c.kind === "channel_ferry"
          ? <div key={c.kind + c.name} className="alert info" role="note">{c.icon} <b>Trasa przebiega przez kanał La Manche: {c.name}.</b>{d.fees.channel ? ` Doliczono ${eur(d.fees.channel)}.` : " Opłata nie jest wliczona (ustaw ją w ustawieniach)."}</div>
          : c.kind === "ferry" ? <div key={c.kind + c.name} className="alert info" role="note">{c.icon} <b>Trasa zawiera przeprawę promową:</b> {c.name}. Koszt przeprawy nie jest wliczony.</div>
          : c.kind === "alpine_tunnel" ? <div key={c.kind + c.name} className="alert warn" role="note">{c.icon} <b>Płatny tunel w Alpach: {c.name}.</b>{d.fees.alpine ? ` Doliczono ${eur(d.fees.alpine)}.` : " Opłata nie jest wliczona (ustaw ją w ustawieniach)."}</div>
          : <div key={c.kind + c.name} className="alert bad" role="alert">{c.icon} <b>Trasa przebiega przez Szwajcarię</b> - nie udało się jej ominąć na odcinku {c.leg + 1}. Przeciągnij linię na obejście (np. przez Francję lub Austrię).</div>)}
        {d && !d.crossings.length && d.route.has_real && <div className="small muted">Na trasie nie wykryto przepraw promowych ani płatnych tuneli alpejskich (wykrywanie na podstawie przebiegu trasy, przybliżone).</div>}
        {d && !d.route.has_real && <div className="alert warn">Brak routingu po drogach{d.route.error ? ` (${d.route.error})` : ""}. Trasa i koszty są orientacyjne (linia prosta × {String(d.route.factor).replace(".", ",")}).</div>}
        {d && d.route.has_real && !d.route.straight_legs.length && <div className="alert ok">Trasa po drogach dla ciężarówek ({d.route.provider}): {fmtInt(d.route.km)} km, {fmtDec1(d.route.hours)} h jazdy.</div>}
        {v.estimated_ids.length > 0 && (
          <div className="alert est" role="note">
            <b>W przychodzie są ceny szacunkowe</b> ({v.estimated_ids.length} z {v.order_ids.length} zleceń{v.estimated_revenue != null && v.revenue > 0 ? `, ${eur(v.estimated_revenue)} z ${eur(v.revenue)} = ${Math.round((100 * v.estimated_revenue) / v.revenue)}% przychodu` : ""}) -
            zysk wariantu jest tyle wart, na ile trafne są te szacunki.{v.profit_firm != null && <> Zysk bez cen szacunkowych: <b className={v.profit_firm < 0 ? "neg" : ""}>{eur(v.profit_firm)}</b>{v.profit_firm < 0 ? " 🔴" : ""}.</>}
            <ul className="est-rules">{(v.estimated ?? []).map((e) => <li key={e.id}><b>{e.id}: ~{eur(e.price)}</b> <span className="muted">({e.rule || "reguła"})</span><div className="small">{e.note}</div></li>)}</ul>
          </div>
        )}
          </Mod>
        </div>
      </div>
      <Mod id="kroki" title="Przebieg krok po kroku">
        {!d && <div className="empty">Ładowanie…</div>}
        {d && (
          <>
            <StepsTable rows={d.steps} meta={d.steps_meta ?? []} orders={byId} onReorder={onReorder} onEditOrder={onEditOrder} onEditMany={onEditMany} />
          </>
        )}
      </Mod>
      <Mod id="edycja" title="Zlecenia w wariancie - edycja">
        {!d && <div className="empty">Ładowanie…</div>}
        {d && (
            <VariantEditor rows={d.orders_table} mandatory={mandatory} fixed={fixed} fixedApplied={fixedApplied} checked={checked} onStatus={onStatus} others={all} onSave={onEdit} orders={byId} onEditOrder={onEditOrder} onEditMany={onEditMany} />
        )}
      </Mod>
      <Mod id="zlecenia" title="Zlecenia w wariancie" fold defaultOpen={false}>
        {!d && <div className="empty">Ładowanie…</div>}
        {d && (
          <>
            <p className="small muted">Kolumna „Kody do wyszukania” pozwala znaleźć ofertę na giełdzie bez nazwy zleceniodawcy (pomagają też LDM, waga i cena). Zleceniodawcę, miejsca, daty, LDM, wagę, dystans i cenę można poprawić w tabeli - zmiana zapisuje się w zleceniu (także w historii ofert i w trasach Kalkulatora) i przelicza wyniki.</p>
            <OrdersTable rows={d.orders_table} flags={d.flags} tpl={tpl} orders={byId} onEditOrder={onEditOrder} onEditMany={onEditMany} />
          </>
        )}
        {d && <div className="small muted">{rows.length} {plural(rows.length, "zlecenie", "zlecenia", "zleceń")} w wariancie, w kolejności załadunków.</div>}
      </Mod>
    </div>
  );
}
