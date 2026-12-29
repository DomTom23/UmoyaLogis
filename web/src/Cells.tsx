import { formatDecimal, NUM_HINT, numberIn } from "./num";
import { Fragment, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, ChevronDown, Star } from "lucide-react";
import { PaidEditor } from "./PaidEditor";
import { PlaceEditor } from "./PlaceEditor";
import type { Col } from "./columns";
import { displayText } from "./columns";
import { useTableCtx } from "./ctx";
import { fmtDec1, fmtInt, fmtMoney, heavyTitle, initials, plural, splitPlace } from "./format";
import type { TRow } from "./rows";
import type { Cell } from "./types";
import { CheckBadges, checksOf } from "./checks";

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
export function Editable({ display, raw, type, options, suggestions, onCommit, label, title }: {
  display: React.ReactNode; raw: string; type: "text" | "money" | "select" | "date"; label?: string; title?: string;
  options?: { value: string; label: string }[]; suggestions?: string[]; onCommit: (v: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const money = type === "money";
  const shown = money && raw !== "" ? formatDecimal(Number(raw)) : raw;       // w polu z przecinkiem, jak wpisuje użytkownik
  const [val, setVal] = useState(shown);
  const ref = useRef<HTMLInputElement & HTMLSelectElement>(null);
  useEffect(() => { if (editing) ref.current?.focus(); }, [editing]);
  useEffect(() => { setVal(shown); }, [shown]);
  const bad = money && numberIn(val, 0) === undefined;
  const done = (commit: boolean) => {
    if (commit && bad) return;                                               // błędna liczba: pole zostaje otwarte (czerwone), nic się nie zapisuje; Esc porzuca
    setEditing(false);
    if (commit && val !== shown) {
      const n = money ? numberIn(val, 0) : undefined;
      onCommit(money ? (n === null || n === undefined ? "" : String(n)) : val);
    } else setVal(shown);
  };
  if (!editing) return <span className="editable" title={title ?? "Kliknij, aby edytować"} role="button" tabIndex={0} onClick={() => setEditing(true)}
                             onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setEditing(true); } }}>{display}</span>;
  const common = {
    ref, className: "cell-input", value: val, onBlur: () => done(true), "aria-label": label ?? "Edytuj wartość",
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); },
  };
  return type === "select"
    ? <select {...common} onChange={(e) => { setVal(e.target.value); }}>
        {options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    : <input {...common} type={type === "date" ? "date" : "text"} inputMode={money ? "decimal" : undefined} aria-invalid={bad || undefined}
             className={bad ? "cell-input invalid" : "cell-input"} title={bad ? NUM_HINT : undefined}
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
function SelectCell({ value, options, className, onChange, title }: {
  value: string; options: { value: string; label: string }[]; className?: string; onChange: (v: string) => void; title?: string;
}) {
  const [v, setV] = useState(value);
  useEffect(() => { setV(value); }, [value]);
  return (
    <select className={`cell-select ${className ?? ""}`} value={v} title={title} onChange={(e) => { setV(e.target.value); onChange(e.target.value); }}>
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
  if (row.status === "done") return <span title="Trasa zakończona - płatne odcinki są zamrożone (wznów trasę, aby je zmienić)">{typeof total === "number" ? fmtMoney(total) : "—"}{n ? <small className="muted"> · {n} odc.</small> : null}</span>;
  return (
    <>
      <button ref={btn} className="paid-btn" onClick={() => setOpen(!open)} title="Płatne odcinki trasy: prom, pociąg, tunel, inne">
        <span>{typeof total === "number" ? fmtMoney(total) : "—"}</span>
        {n > 0 && <small>{n} odc.</small>}<ChevronDown size={13} />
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

/** Po zakończeniu trasy zmieniają się tylko płatności, dyspozytor (i uwaga); reszta jest zamrożona razem z liczbami trasy. */
const DONE_EDITABLE = ["pay_status", "pay_term_days", "dispatcher"];

export function CellView({ col, row }: { col: Col; row: TRow }) {
  const ctx = useTableCtx();
  const v = row.cells[col.key] ?? null;
  const isOrder = row.kind === "order";
  const readOnly = isOrder && row.status === "done" && !DONE_EDITABLE.includes(col.field ?? "");       // zakończona trasa: bez edycji liczb, miejsc, dat, zleceniodawcy
  const canEdit = isOrder && col.edit && !readOnly;
  if (row.kind === "variant" && !row.variant?.loaded && col.kind !== "code") return <span className="muted">…</span>;    // arkusz wariantu jeszcze się liczy

  if (col.kind === "driver") {                                   // kierowca jest własnością trasy (wiersz trasy); wiersze zleceń i wariantów są puste
    if (row.kind !== "route") return <span className="muted">—</span>;
    const cur = row.route.driver || "";
    const names = [...new Set([...ctx.config.drivers, ...(cur ? [cur] : [])])].sort((a, b) => a.localeCompare(b, "pl"));
    return (
      <select className="cell-select" aria-label={`Kierowca trasy ${row.route.code}`} value={cur} title="Kierowca trasy (lista rozwijana)"
              onChange={(e) => { if (e.target.value === "__manage") ctx.onManageDrivers(); else ctx.onSetDriver(row.route.route_id, e.target.value); }}>
        <option value="">— wybierz —</option>
        {names.map((n) => <option key={n} value={n}>{n}</option>)}
        <option value="__manage">＋ Kierowcy…</option>
      </select>
    );
  }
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
    const due = row.cells["Płatność do"];
    return <SelectCell value={v ? String(v).split(" ")[0] : ""} options={options} title={due ? `Termin płatności - płatność do ${due}` : "Termin płatności"}
                       onChange={(x) => ctx.onEdit(row, "pay_term_days", x === "" ? null : Number(x))} />;
  }
  if (isOrder && col.field === "dispatcher") {
    return <Editable label={`Dyspozytor, zlecenie ${row.orderId}`} display={<Person value={v} />} raw={String(v ?? "")} type="text" suggestions={ctx.dispatchers}
                     onCommit={(x) => ctx.onEdit(row, "dispatcher", x)} />;
  }

  if (col.kind === "code") return <CodeCell row={row} />;
  if (col.kind === "check") {
    if (!isOrder || readOnly) return <span className="muted">{(v as boolean) ? "✓" : ""}</span>;
    return <CheckCell value={Boolean(v)} onChange={(b) => ctx.onEdit(row, "cancelled", b)} />;
  }
  if (col.kind === "place") {
    const o = isOrder && col.place && !readOnly ? orderOf(row) : null;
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
  else if (col.kind !== "money" && col.kind !== "pay" && col.kind !== "person") {      // kwoty zostają sformatowane (fmtMoney)
    const txt = displayText(v);
    node = !txt ? <span className="muted">—</span> : col.key === "Zleceniodawca" ? <span className="clamp2" title={txt}>{txt}</span> : txt;     // długa nazwa firmy: najwyżej 2 wiersze, całość w podpowiedzi
  }

  if (isOrder && col.data && !readOnly) {                                          // liczba lub data zlecenia: edycja w komórce, zapis i przeliczenie trasy od razu
    const o = orderOf(row);
    const field = col.data.field;
    const rawVal = o ? o[field] : null;
    const hint = heavyHint(row, col);
    return <Editable label={`${col.label}, zlecenie ${row.orderId}`} display={node} raw={rawVal === null || rawVal === undefined ? "" : String(rawVal)} type={col.data.type === "date" ? "date" : "money"}
                     title={hint ? `${hint} Kliknij, aby edytować.` : undefined}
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

/** Ciężka oferta (więcej ton na 1 LDM niż norma z ustawień): opis do podpowiedzi w komórce LDM / Waga zlecenia, inaczej null. Oferta nie jest wykluczana, tylko zaznaczona. */
export function heavyHint(row: TRow, col: Col): string | null {
  if (row.kind !== "order" || (col.key !== "LDM" && col.key !== "Waga (t)")) return null;
  const c = row.route.children.find((x) => x.order_id === row.orderId);
  if (!c || !c.heavy) return null;
  return heavyTitle(typeof c["Waga (t)"] === "number" ? c["Waga (t)"] : null, typeof c["LDM"] === "number" ? c["LDM"] : null);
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

/** Nazwa wariantu edytowana w tabeli: klik -> pole, Enter zapisuje, Esc anuluje (bez zmiany wersji planu, więc nie koliduje z edycją zleceń). */
function VariantName({ variantId, label, editable, className }: { variantId: number; label: string; editable: boolean; className?: string }) {
  const ctx = useTableCtx();
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState(label);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => { if (editing) { ref.current?.focus(); ref.current?.select(); } }, [editing]);
  useEffect(() => { setVal(label); }, [label]);
  if (!editable) return <span className={className} title="Nazwa wariantu">{label}</span>;
  const done = (commit: boolean) => {
    setEditing(false);
    const next = val.trim();
    if (commit && next && next !== label) ctx.onRenameVariant(variantId, next);
    else setVal(label);
  };
  if (!editing) {
    return <span className={`editable ${className ?? ""}`} role="button" tabIndex={0} title="Kliknij, aby zmienić nazwę wariantu" aria-label={`Nazwa wariantu: ${label}. Kliknij, aby zmienić`}
                 onClick={() => setEditing(true)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setEditing(true); } }}>{label}</span>;
  }
  return <input ref={ref} className="cell-input variant-input" value={val} maxLength={60} aria-label="Nazwa wariantu" onChange={(e) => setVal(e.target.value)} onBlur={() => done(true)}
                onKeyDown={(e) => { if (e.key === "Enter") done(true); if (e.key === "Escape") { e.stopPropagation(); done(false); } }} />;
}

/** Tekst, który w wąskiej kolumnie można złamać po „-” i „/” (numery tras i zleceń); w DOM zostaje bez zmian (<wbr>). */
const Breakable = ({ text }: { text: string }) => <>{text.split(/(?<=[-/])/).map((p, i) => <Fragment key={i}>{i > 0 && <wbr />}{p}</Fragment>)}</>;

const dateOnly = (iso: string | null | undefined) => (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");

/** Pierwsza kolumna: trasa (numer, wariant i status), wariant trasy roboczej (gwiazdka = wybrany, nazwa do edycji) albo zlecenie ("z oferty …"). */
function CodeCell({ row }: { row: TRow }) {
  const ctx = useTableCtx();
  const code = displayText(row.cells["Nr trasy/zlecenia"]);
  if (row.kind === "order") {
    const marks = checksOf(row.route.children.find((x) => x.order_id === row.orderId));
    return (
      <div className="code-child">
        <span className="dot" style={{ background: DOTS[(row.index ?? 0) % DOTS.length] }} />
        <div>
          <a className="link" onClick={() => ctx.onOpenRoute(row)}><Breakable text={code} /></a>
          <div className="small muted">z oferty {row.orderId}</div>
          <CheckBadges items={marks} />
        </div>
      </div>
    );
  }
  if (row.kind === "variant") {
    const v = row.variant!;
    return (
      <div className="code-variant">
        <button className={`star-btn ${v.chosen ? "on" : ""}`} disabled={v.chosen} aria-label={v.chosen ? `Wariant ${v.label} jest wybrany` : `Wybierz wariant ${v.label}`}
                title={v.chosen ? "Wariant wybrany dla trasy (to on liczy się w trasie i pojedzie po jej rozpoczęciu)" : "Wybierz ten wariant dla trasy"}
                onClick={() => ctx.onChooseVariant(row.route.route_id, v.id)}><Star size={14} className={v.chosen ? "star" : ""} /></button>
        <div>
          <VariantName variantId={v.id} label={v.label} editable className="variant-name" />
          <div className="small muted">{v.n_orders} {plural(v.n_orders, "zlecenie", "zlecenia", "zleceń")}{v.loaded ? "" : " · liczenie…"}</div>
        </div>
      </div>
    );
  }
  const r = row.route;
  const n = r.variants.length;
  return (
    <div>
      <a className="link strong" onClick={() => ctx.onOpenRoute(row)}><Breakable text={code} /></a>
      {r.problems.length > 0 && row.status !== "done" && (
        <span className="row-warn" role="img" aria-label={`Ostrzeżenia trasy ${r.code}: ${r.problems.join(" ")}`} title={r.problems.join("\n")}><AlertTriangle size={13} /></span>)}
      {r.over_std ? <CheckBadges items={[{ code: "over_std", why: r.over_std }]} /> : null}
      <div className="route-sub">
        {row.status === "draft"
          ? <span className="small muted" title="Warianty rozwiniesz strzałką - tam zmienisz nazwy i porównasz warianty">{n} {plural(n, "wariant", "warianty", "wariantów")}</span>
          : <span className="variant-tag" title={row.status === "done" ? "Wariant końcowy trasy" : "Wariant, którym jedzie trasa"}>
              <Star size={12} className="star" /> <VariantName variantId={r.variant_id} label={r.label} editable={row.status === "active"} />
            </span>}
        {row.status === "active" && r.started_at && <span className="small muted"> · od {dateOnly(r.started_at)}</span>}
        {row.status === "done" && r.finished_at && <span className="small muted" title={r.finished_by ? `Zakończył(a): ${r.finished_by}` : undefined}> · zakończona {dateOnly(r.finished_at)}</span>}
        {r.variants_hidden > 0 && <span className="small muted" title="Pozostałe warianty wrócą po cofnięciu trasy do roboczych"> · +{r.variants_hidden} schowane</span>}
      </div>
    </div>
  );
}
const DOTS = ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#0891b2", "#dc2626"];
