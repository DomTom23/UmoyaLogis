import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Star } from "lucide-react";
import { PaidEditor } from "./PaidEditor";
import { PlaceEditor } from "./PlaceEditor";
import type { Col } from "./columns";
import { displayText } from "./columns";
import { useTableCtx } from "./ctx";
import { fmtDec1, fmtInt, fmtMoney, initials, splitPlace } from "./format";
import type { TRow } from "./rows";
import type { Cell } from "./types";

export function PlaceChip({ value }: { value: Cell }) {
  const { cc, name } = splitPlace(value);
  if (!cc && !name) return <span className="muted">—</span>;
  return <span className="chip-place">{cc && <b>{cc}</b>}<span>{name}</span></span>;
}

const PAY_CLASS: Record<string, string> = { "nieopłacone": "pay-unpaid", "opłacone": "pay-paid", "przeterminowane": "pay-overdue" };
export const PayBadge = ({ value }: { value: Cell }) =>
  value ? <span className={`badge ${PAY_CLASS[String(value)] ?? ""}`}>{String(value).charAt(0).toUpperCase() + String(value).slice(1)}</span> : <span className="muted">—</span>;

export const Person = ({ value }: { value: Cell }) =>
  value ? <span className="person"><span className="avatar">{initials(String(value))}</span>{String(value)}</span> : <span className="muted">—</span>;

/** Pole edytowane po kliknięciu: tekst, kwota albo lista; zapis przy Enter / utracie fokusu, Esc anuluje. */
function Editable({ display, raw, type, options, suggestions, onCommit, label }: {
  display: React.ReactNode; raw: string; type: "text" | "money" | "select" | "date"; label?: string;
  options?: { value: string; label: string }[]; suggestions?: string[]; onCommit: (v: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState(raw);
  const ref = useRef<HTMLInputElement & HTMLSelectElement>(null);
  useEffect(() => { if (editing) ref.current?.focus(); }, [editing]);
  useEffect(() => { setVal(raw); }, [raw]);
  const done = (commit: boolean) => {
    setEditing(false);
    if (commit && val !== raw) onCommit(val);
    else setVal(raw);
  };
  if (!editing) return <span className="editable" title="Kliknij, aby edytować" role="button" tabIndex={0} onClick={() => setEditing(true)}
                             onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setEditing(true); } }}>{display}</span>;
  const common = {
    ref, className: "cell-input", value: val, onBlur: () => done(true), "aria-label": label ?? "Edytuj wartość",
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); },
  };
  return type === "select"
    ? <select {...common} onChange={(e) => { setVal(e.target.value); }}>
        {options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    : <input {...common} type={type === "money" ? "number" : type === "date" ? "date" : "text"} step={type === "money" ? "0.01" : undefined} min={type === "money" ? 0 : undefined}
             onChange={(e) => setVal(e.target.value)} list={suggestions ? "dispatchers" : undefined} />;
}

/** Pole wyboru z natychmiastową reakcją (zapis na serwerze i odświeżenie tabeli trwają chwilę). */
function CheckCell({ value, onChange }: { value: boolean; onChange: (b: boolean) => void }) {
  const [v, setV] = useState(value);
  useEffect(() => { setV(value); }, [value]);
  return <input type="checkbox" className="check" checked={v} title="Zlecenie anulowane: liczy się tylko dodatkowe wynagrodzenie"
                onChange={(e) => { setV(e.target.checked); onChange(e.target.checked); }} />;
}

/** Lista rozwijana widoczna w komórce (status płatności, termin płatności) - zmiana zapisuje się od razu. */
function SelectCell({ value, options, className, onChange }: {
  value: string; options: { value: string; label: string }[]; className?: string; onChange: (v: string) => void;
}) {
  const [v, setV] = useState(value);
  useEffect(() => { setV(value); }, [value]);
  return (
    <select className={`cell-select ${className ?? ""}`} value={v} onChange={(e) => { setV(e.target.value); onChange(e.target.value); }}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

/** Prom/tunel: kwota w wierszu trasy + lista rozwijana do wyboru płatnych odcinków (prom, pociąg, tunel, inny). */
function PaidCell({ row }: { row: TRow }) {
  const ctx = useTableCtx();
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const r = row.route;
  const total = row.cells["Prom/tunel (€)"];
  const rect = open ? btn.current?.getBoundingClientRect() : undefined;
  const n = r.paid_sections.length;
  return (
    <>
      <button ref={btn} className="paid-btn" onClick={() => setOpen(!open)} title="Płatne odcinki trasy: prom, pociąg, tunel, inne">
        <span>{typeof total === "number" ? fmtMoney(total) : "—"}</span>
        <small>{n ? `${n} odc.` : "wybierz"}</small><ChevronDown size={14} />
      </button>
      {open && rect && createPortal(
        <div className="paid-pop-shade" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
          <div className="paid-pop" style={{ top: Math.min(rect.bottom + 4, window.innerHeight - 340), left: Math.max(8, Math.min(rect.right - 480, window.innerWidth - 500)) }}>
            <b>Płatne odcinki trasy {r.code}</b>
            <p className="small muted">Wybierz rodzaj (prom, pociąg, tunel, inny), opis i koszt. Przeprawy wykryte na trasie
              ({r.crossings.length ? r.crossings.map((c) => c.name).join("; ") : "brak"}) są wliczone osobno.</p>
            <PaidEditor sections={r.paid_sections} kinds={ctx.config.paid_kinds} compact onSave={(s) => { ctx.onSavePaid(r, s); setOpen(false); }} />
          </div>
        </div>, document.body)}
    </>
  );
}

export function CellView({ col, row }: { col: Col; row: TRow }) {
  const ctx = useTableCtx();
  const v = row.cells[col.key] ?? null;
  const isOrder = row.kind === "order";
  const canEdit = isOrder && col.edit;

  if (col.kind === "paid") {
    if (!isOrder) return <PaidCell row={row} />;
    return typeof v === "number" ? <span title="Udział zlecenia w kosztach przepraw trasy (wg km zlecenia); płatne odcinki edytujesz w wierszu trasy">{fmtMoney(v)}</span> : <span className="muted">—</span>;
  }
  if (isOrder && col.kind === "pay") {
    const options = ctx.config.pay_statuses.map((s) => ({ value: s, label: s.charAt(0).toUpperCase() + s.slice(1) }));
    return <SelectCell value={String(v ?? options[0].value)} options={options} className={PAY_CLASS[String(v)] ?? ""}
                       onChange={(x) => ctx.onEdit(row, "pay_status", x)} />;
  }
  if (isOrder && col.kind === "term") {
    const options = [{ value: "", label: "— wybierz —" }, ...ctx.config.pay_terms.map((d) => ({ value: String(d), label: `${d} dni` }))];
    return <SelectCell value={v ? String(v).split(" ")[0] : ""} options={options}
                       onChange={(x) => ctx.onEdit(row, "pay_term_days", x === "" ? null : Number(x))} />;
  }
  if (isOrder && col.field === "dispatcher") {
    return <Editable label={`Dyspozytor, zlecenie ${row.orderId}`} display={<Person value={v} />} raw={String(v ?? "")} type="text" suggestions={ctx.dispatchers}
                     onCommit={(x) => ctx.onEdit(row, "dispatcher", x)} />;
  }

  if (col.kind === "code") return <CodeCell row={row} />;
  if (col.kind === "check") {
    if (!isOrder) return <span className="muted">{(v as boolean) ? "✓" : ""}</span>;
    return <CheckCell value={Boolean(v)} onChange={(b) => ctx.onEdit(row, "cancelled", b)} />;
  }
  if (col.kind === "place") {
    const o = isOrder && col.place ? orderOf(row) : null;
    if (!o || !col.place) return <PlaceChip value={v} />;
    const side = col.place;
    return (
      <PlaceEditor label={`${col.label}, zlecenie ${row.orderId}`} value={{ country: String(o[`${side}_country`] ?? ""), postal: String(o[`${side}_postal`] ?? ""), city: String(o[`${side}_city`] ?? "") }}
                   onSave={(p) => ctx.onEditData(row, { [`${side}_country`]: p.country, [`${side}_postal`]: p.postal, [`${side}_city`]: p.city })}>
        <PlaceChip value={v} />
      </PlaceEditor>
    );
  }

  let node: React.ReactNode;
  if (col.kind === "pay") node = isOrder ? <PayBadge value={v} /> : <span className="muted">—</span>;
  else if (col.kind === "person") node = isOrder ? <Person value={v} /> : <span className="muted">—</span>;
  else if (col.kind === "money") node = v === null ? <span className="muted">{canEdit ? "0,00" : "—"}</span> : fmtMoney(v);
  const est = col.key === "Frachty (€)" ? estimateOf(row) : null;
  if (est && v !== null) {                                     // cena szacunkowa (nie z oferty): żółte tło, „~”, odznaka, opis po najechaniu
    node = <span className="est-fracht" title={est.title} aria-label={`${fmtMoney(v)} - ${est.title}`}><span className="est-price">~{fmtMoney(v)}</span><span className="badge est">{est.badge}</span></span>;
  }
  else if (col.kind === "int") node = v === null ? <span className="muted">—</span> : fmtInt(v);
  else if (col.kind === "dec1") node = v === null ? <span className="muted">—</span> : fmtDec1(v);
  else if (col.kind === "rate") node = v === null ? <span className="muted">—</span> : fmtMoney(v);
  else if (col.kind === "margin") {
    node = typeof v === "number"
      ? <span className={v >= 0 ? "pos" : "neg"}>{fmtMoney(v)}</span> : <span className="muted">—</span>;
  } else if (col.kind === "term") node = v ? displayText(v) : <span className="muted">—</span>;
  else node = displayText(v) || <span className="muted">—</span>;

  if (isOrder && col.data) {                                                       // liczba lub data zlecenia: edycja w komórce, zapis i przeliczenie trasy od razu
    const o = orderOf(row);
    const field = col.data.field;
    const rawVal = o ? o[field] : null;
    return <Editable label={`${col.label}, zlecenie ${row.orderId}`} display={node} raw={rawVal === null || rawVal === undefined ? "" : String(rawVal)} type={col.data.type === "date" ? "date" : "money"}
                     onCommit={(s) => { if (col.data!.type === "num" && s !== "" && Number(s) < 0) return; ctx.onEditData(row, { [field]: s === "" ? null : col.data!.type === "num" ? Number(s) : s }); }} />;
  }
  if (!canEdit) return <>{node}</>;
  const raw = col.kind === "money" ? String(v ?? 0) : col.field === "pay_term_days" ? String(v ? String(v).split(" ")[0] : "") : String(v ?? "");
  const commit = (s: string) => {
    if (col.edit === "money") ctx.onEdit(row, col.field!, Number(s || 0));
    else if (col.field === "pay_term_days") ctx.onEdit(row, col.field, s === "" ? null : Number(s));
    else ctx.onEdit(row, col.field!, s);
  };
  if (col.edit === "select") {
    const options = col.field === "pay_status"
      ? ctx.config.pay_statuses.map((s) => ({ value: s, label: s.charAt(0).toUpperCase() + s.slice(1) }))
      : [{ value: "", label: "—" }, ...ctx.config.pay_terms.map((d) => ({ value: String(d), label: `${d} dni` }))];
    return <Editable label={`${col.label}, zlecenie ${row.orderId}`} display={node} raw={raw} type="select" options={options} onCommit={commit} />;
  }
  return <Editable label={`${col.label}, zlecenie ${row.orderId}`} display={node} raw={raw} type={col.edit === "money" ? "money" : "text"} onCommit={commit} />;
}

/** Dane zlecenia z planu (surowe wartości: kody, daty ISO, liczby) - do edycji w komórce. */
function orderOf(row: TRow) {
  return row.route.orders.find((x) => x.id === row.orderId) ?? null;
}

/** Ceny szacunkowe we frachcie wiersza: zlecenie (znacznik z planu) albo trasa (które zlecenia mają szacunek). */
function estimateOf(row: TRow): { title: string; badge: string } | null {
  if (row.kind === "order") {
    const c = row.route.children.find((x) => x.order_id === row.orderId);
    return c && c.price_estimated ? { title: `Cena szacunkowa (nie z oferty). ${String(c.price_note || c.price_rule || "")} Wpisz cenę ręcznie, aby zastąpić szacunek.`, badge: "szac." } : null;
  }
  const e = row.route.estimated_orders ?? [];
  return e.length ? { title: `We frachcie trasy są ceny szacunkowe (nie z ofert): ${e.map((x) => `${x.id} ~${Math.round(x.price)} € - ${x.note || x.rule}`).join(" | ")}`, badge: `szac. ${e.length}` } : null;
}

/** Pierwsza kolumna: trasa (z wyborem wariantu) albo zlecenie ("Z oferty …") jak na liście Trasy/Zlecenia. */
function CodeCell({ row }: { row: TRow }) {
  const ctx = useTableCtx();
  const code = displayText(row.cells["Nr trasy/zlecenia"]);
  if (row.kind === "order") {
    return (
      <div className="code-child">
        <span className="dot" style={{ background: DOTS[(row.index ?? 0) % DOTS.length] }} />
        <div>
          <a className="link" onClick={() => ctx.onOpenRoute(row)}>{code}</a>
          <div className="small muted">z oferty {row.orderId}</div>
        </div>
      </div>
    );
  }
  const r = row.route;
  return (
    <div>
      <a className="link strong" onClick={() => ctx.onOpenRoute(row)}>{code}</a>
      <div className="variant-pick">
        <select value={r.variant_id} onChange={(e) => ctx.onSelectVariant(r.route_id, Number(e.target.value))} title="Wariant trasy">
          {r.variants.map((v) => <option key={v.id} value={v.id}>{v.label}{v.active ? " ⭐" : ""} ({v.n_orders})</option>)}
        </select>
        {r.variant_id === r.active_variant_id && <Star size={13} className="star" />}
      </div>
    </div>
  );
}
const DOTS = ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#0891b2", "#dc2626"];
