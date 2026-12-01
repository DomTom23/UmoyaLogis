import { useEffect, useRef, useState } from "react";
import { Star } from "lucide-react";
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
function Editable({ display, raw, type, options, onCommit }: {
  display: React.ReactNode; raw: string; type: "text" | "money" | "select";
  options?: { value: string; label: string }[]; onCommit: (v: string) => void;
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
  if (!editing) return <span className="editable" title="Kliknij, aby edytować" onClick={() => setEditing(true)}>{display}</span>;
  const common = {
    ref, className: "cell-input", value: val, onBlur: () => done(true),
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); },
  };
  return type === "select"
    ? <select {...common} onChange={(e) => { setVal(e.target.value); }}>
        {options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    : <input {...common} type={type === "money" ? "number" : "text"} step={type === "money" ? "0.01" : undefined} min={type === "money" ? 0 : undefined}
             onChange={(e) => setVal(e.target.value)} />;
}

/** Pole wyboru z natychmiastową reakcją (zapis na serwerze i odświeżenie tabeli trwają chwilę). */
function CheckCell({ value, onChange }: { value: boolean; onChange: (b: boolean) => void }) {
  const [v, setV] = useState(value);
  useEffect(() => { setV(value); }, [value]);
  return <input type="checkbox" className="check" checked={v} title="Zlecenie anulowane: liczy się tylko dodatkowe wynagrodzenie"
                onChange={(e) => { setV(e.target.checked); onChange(e.target.checked); }} />;
}

export function CellView({ col, row }: { col: Col; row: TRow }) {
  const ctx = useTableCtx();
  const v = row.cells[col.key] ?? null;
  const isOrder = row.kind === "order";
  const canEdit = isOrder && col.edit;

  if (col.kind === "code") return <CodeCell row={row} />;
  if (col.kind === "check") {
    if (!isOrder) return <span className="muted">{(v as boolean) ? "✓" : ""}</span>;
    return <CheckCell value={Boolean(v)} onChange={(b) => ctx.onEdit(row, "cancelled", b)} />;
  }
  if (col.kind === "place") return <PlaceChip value={v} />;

  let node: React.ReactNode;
  if (col.kind === "pay") node = isOrder ? <PayBadge value={v} /> : <span className="muted">—</span>;
  else if (col.kind === "person") node = isOrder ? <Person value={v} /> : <span className="muted">—</span>;
  else if (col.kind === "money") node = v === null ? <span className="muted">{canEdit ? "0,00" : "—"}</span> : fmtMoney(v);
  else if (col.kind === "int") node = v === null ? <span className="muted">—</span> : fmtInt(v);
  else if (col.kind === "dec1") node = v === null ? <span className="muted">—</span> : fmtDec1(v);
  else if (col.kind === "rate") node = v === null ? <span className="muted">—</span> : fmtMoney(v);
  else if (col.kind === "margin") {
    node = typeof v === "number"
      ? <span className={v >= 0 ? "pos" : "neg"}>{fmtMoney(v)}</span> : <span className="muted">—</span>;
  } else if (col.kind === "term") node = v ? displayText(v) : <span className="muted">—</span>;
  else node = displayText(v) || <span className="muted">—</span>;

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
    return <Editable display={node} raw={raw} type="select" options={options} onCommit={commit} />;
  }
  return <Editable display={node} raw={raw} type={col.edit === "money" ? "money" : "text"} onCommit={commit} />;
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
          <a className="link" onClick={() => ctx.onOpenRoute(row)}>Zlecenie {String((row.index ?? 0) + 1)}</a>
          <div className="small muted">{code.split("-").slice(-1)[0] && `${code} · z oferty ${row.orderId}`}</div>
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
