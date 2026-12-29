import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { simApi } from "../api";
import { ChevronDown, ChevronRight, HelpCircle, Plus, Trash2, PanelLeftClose } from "lucide-react";
import { formatDecimal, numberIn, NumInput, parseDecimal } from "../num";
import type { CountryRate, FieldWhen, Rule, SettingValue, SimField, SimGroup, SimSettings } from "./types";

type Values = Record<string, SettingValue>;

const active = (when: FieldWhen, values: Values) =>
  !when || (when.truthy !== undefined ? Boolean(values[when.key]) === when.truthy : values[when.key] === when.equals);

function Help({ text }: { text?: string }) {
  return text ? <span className="help" title={text} aria-label={text} role="img" tabIndex={0}><HelpCircle size={13} /></span> : null;
}

/** Pole liczbowe ustawień (przecinek albo kropka; poza zakresem = czerwona ramka, nic się nie zapisuje; puste = bez zmian). */
function NumberField({ f, value, disabled, onChange }: { f: SimField; value: number; disabled: boolean; onChange: (v: number) => void }) {
  return (
    <label className={`sim-field ${disabled ? "off" : ""}`}>
      <span className="lbl">{f.label}<Help text={f.help} /></span>
      <span className="inp">
        <NumInput value={value} min={f.min} max={f.max} disabled={disabled} onValue={(n) => { if (n !== null) onChange(f.int ? Math.round(n) : n); }} />
        {f.unit && <em>{f.unit}</em>}
      </span>
    </label>
  );
}

const TYPICAL_COUNTRIES = ["DE", "FR", "PL", "CZ", "AT", "IT", "ES", "NL", "BE", "LU", "CH", "GB", "DK", "SK", "HU", "SI"];
interface CountryText { cc: string; toll: string; fuel: string }
const toText = (r: CountryRate): CountryText => ({ cc: r.cc, toll: formatDecimal(r.toll), fuel: formatDecimal(r.fuel) });
const TOLL_RANGE = [0, 2] as const, FUEL_RANGE = [0.5, 4] as const;                       // zakresy jak na serwerze (ltl/countries.py)
const rateOk = (r: CountryText) => numberIn(r.toll, ...TOLL_RANGE) !== undefined && numberIn(r.fuel, ...FUEL_RANGE) !== undefined;
const validCc = (cc: string) => /^[A-Za-z]{2}$/.test(cc.trim());
const toRate = (r: CountryText): CountryRate => ({ cc: r.cc.trim().toUpperCase(), toll: numberIn(r.toll, ...TOLL_RANGE) ?? null, fuel: numberIn(r.fuel, ...FUEL_RANGE) ?? null });

/** Tabela stawek myta (EUR/km) i paliwa (EUR/l) wg kraju; puste pole = stawka ogólna (pokazana jako podpowiedź). Zapisują się kompletne wiersze (kod z 2 liter). */
function CountriesEditor({ f, value, general, onChange }: { f: SimField; value: CountryRate[]; general: { toll: number; fuel: number }; onChange: (rows: CountryRate[]) => void }) {
  const [rows, setRows] = useState<CountryText[]>(() => value.map(toText));
  const sig = JSON.stringify(value);
  const sent = useRef(sig);
  useEffect(() => {                                           // zmiana z zewnątrz (inna karta, zapis na serwerze): przyjmij, zachowując wiersze, które ktoś dopiero wypełnia
    if (sig === sent.current) return;
    sent.current = sig;
    setRows((cur) => [...value.map(toText), ...cur.filter((r) => !validCc(r.cc))]);
  }, [sig]);   // eslint-disable-line react-hooks/exhaustive-deps
  const push = (next: CountryText[]) => {
    setRows(next);
    if (!next.filter((r) => validCc(r.cc)).every(rateOk)) return;                          // błędna liczba: czekamy na poprawkę, zapisane stawki zostają
    const ok = next.filter((r) => validCc(r.cc)).map(toRate);
    sent.current = JSON.stringify(ok);
    onChange(ok);
  };
  const set = (i: number, patch: Partial<CountryText>) => push(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const missing = TYPICAL_COUNTRIES.filter((c) => !rows.some((r) => r.cc.trim().toUpperCase() === c));
  return (
    <div className="sim-field countries">
      <span className="lbl">{f.label}<Help text={f.help} /></span>
      {rows.length > 0 && (
        <table className="mini">
          <thead><tr><th>Kraj</th><th>Myto EUR/km</th><th>Paliwo EUR/l</th><th /></tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className={validCc(r.cc) ? "" : "incomplete"} title={validCc(r.cc) ? undefined : "Wpisz dwuliterowy kod kraju (np. DE) - wiersz zapisze się po uzupełnieniu."}>
                <td><input value={r.cc} maxLength={2} placeholder="DE" onChange={(e) => set(i, { cc: e.target.value.toUpperCase() })} aria-label="Kod kraju" /></td>
                <td><input inputMode="decimal" aria-invalid={numberIn(r.toll, ...TOLL_RANGE) === undefined || undefined} className={numberIn(r.toll, ...TOLL_RANGE) === undefined ? "invalid" : undefined} value={r.toll} placeholder={`ogólne ${general.toll}`} onChange={(e) => set(i, { toll: e.target.value })} aria-label={`Myto w kraju ${r.cc || "?"}`} /></td>
                <td><input inputMode="decimal" aria-invalid={numberIn(r.fuel, ...FUEL_RANGE) === undefined || undefined} className={numberIn(r.fuel, ...FUEL_RANGE) === undefined ? "invalid" : undefined} value={r.fuel} placeholder={`ogólne ${general.fuel}`} onChange={(e) => set(i, { fuel: e.target.value })} aria-label={`Paliwo w kraju ${r.cc || "?"}`} /></td>
                <td><button className="icon-btn sm" title="Usuń kraj" aria-label={`Usuń ${r.cc || "wiersz"}`} onClick={() => push(rows.filter((_, j) => j !== i))}><Trash2 size={14} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="row">
        <button className="btn-sm" onClick={() => setRows([...rows, { cc: "", toll: "", fuel: "" }])}><Plus size={14} /> Dodaj kraj</button>
        {missing.length > 0 && <button className="btn-sm" title="Dopisuje typowe kraje transportu bez stawek - uzupełnij je według oficjalnych taryf" onClick={() => push([...rows, ...missing.map((cc) => ({ cc, toll: "", fuel: "" }))])}>Dodaj typowe kraje</button>}
      </div>
    </div>
  );
}

const fmtTime = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pl-PL", { dateStyle: "short", timeStyle: "short" }) : "—");
const rate = (n: number) => n.toLocaleString("pl-PL", { minimumFractionDigits: 2, maximumFractionDigits: 4 });

/** Skąd są kursy walut: tabela NBP, ostatnia i następna aktualizacja, „Pobierz teraz” (przy kursach ręcznych tylko informacja). */
function FxStatus({ auto }: { auto: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["sim-fx"], queryFn: () => simApi.fx(), staleTime: 15000, refetchInterval: 60000, retry: 0 });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { const t = window.setTimeout(() => void qc.invalidateQueries({ queryKey: ["sim-fx"] }), 1500); return () => window.clearTimeout(t); }, [auto, qc]);       // po zapisie przełącznika na serwerze
  const refresh = async () => {
    setBusy(true); setErr("");
    try { qc.setQueryData(["sim-fx"], await simApi.fxRefresh()); void qc.invalidateQueries({ queryKey: ["sim-settings"] }); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const s = q.data;
  if (!s) return null;
  return (
    <div className="fx-status small" role="status" aria-label="Stan kursów walut">
      {!auto ? <span className="muted">Kursy wpisane ręcznie - serwer ich nie zmienia.</span>
        : s.from_nbp ? <>NBP, tabela <b>{s.table}</b> z {s.date}: <b>{rate(s.rates.pln)}</b> PLN za 1 EUR, <b>{rate(s.rates.gbp)}</b> EUR za 1 GBP, <b>{rate(s.rates.chf)}</b> EUR za 1 CHF.
            <span className="muted"> Ostatnia aktualizacja {fmtTime(s.ok_at)}, następna ok. {fmtTime(s.next_at)}.</span></>
        : <span className="muted">Kursy z NBP zostaną pobrane przy najbliższej aktualizacji (co 12 godzin){s.next_at ? `, ok. ${fmtTime(s.next_at)}` : ""}; do tego czasu obowiązują kursy poniżej.</span>}
      {auto && s.error && <div className="neg">Ostatnia próba nieudana: {s.error} Zostają poprzednie kursy.</div>}
      {err && <div className="neg" role="alert">{err}</div>}
      {auto && <button className="btn-sm" disabled={busy} onClick={() => void refresh()} title="Pobiera aktualną tabelę A z NBP od ręki (nie częściej niż co 30 sekund).">{busy ? "Pobieranie…" : "Pobierz teraz"}</button>}
    </div>
  );
}

export function Field({ f, values, onChange }: { f: SimField; values: Values; onChange: (key: string, v: SettingValue) => void }) {
  const disabled = !active(f.when, values);
  const v = values[f.key];
  if (f.kind === "number") return <NumberField f={f} value={Number(v)} disabled={disabled} onChange={(n) => onChange(f.key, n)} />;
  if (f.kind === "bool") {
    return (
      <label className={`sim-check ${disabled ? "off" : ""}`}>
        <input type="checkbox" checked={Boolean(v)} disabled={disabled} onChange={(e) => onChange(f.key, e.target.checked)} />
        <span>{f.label}</span><Help text={f.help} />
      </label>
    );
  }
  if (f.kind === "choice") {
    const opts = f.options ?? [];
    const short = opts.length <= 4 && opts.every((o) => String(o.label).length <= 12);
    return (
      <div className={`sim-field ${disabled ? "off" : ""}`}>
        <span className="lbl">{f.label}<Help text={f.help} /></span>
        {short ? (
          <div className="seg wrap" role="radiogroup" aria-label={f.label}>
            {opts.map((o) => (
              <button key={String(o.value)} type="button" role="radio" aria-checked={v === o.value} disabled={disabled}
                      className={v === o.value ? "on" : ""} onClick={() => onChange(f.key, o.value)}>{o.label}</button>
            ))}
          </div>
        ) : (
          <select className="sel" value={String(v)} disabled={disabled} onChange={(e) => onChange(f.key, e.target.value)}>
            {opts.map((o) => <option key={String(o.value)} value={String(o.value)}>{o.label}</option>)}
          </select>
        )}
      </div>
    );
  }
  if (f.kind === "text") {
    return (
      <label className={`sim-field ${disabled ? "off" : ""}`}>
        <span className="lbl">{f.label}<Help text={f.help} /></span>
        <input className="text-in" type="url" value={String(v ?? "")} placeholder={f.placeholder} disabled={disabled} spellCheck={false}
               onChange={(e) => onChange(f.key, e.target.value)} />
      </label>
    );
  }
  if (f.kind === "fxstatus") return <FxStatus auto={Boolean(values.s_fxauto)} />;
  if (f.kind === "countries") {
    return <CountriesEditor f={f} value={(Array.isArray(v) ? v : []) as CountryRate[]} general={{ toll: Number(values.s_toll ?? 0), fuel: Number(values.s_fuel ?? 0) }} onChange={(rows) => onChange(f.key, rows)} />;
  }
  if (f.kind === "multi") {
    const cur = (v as string[]) ?? [];
    return (
      <div className="sim-field">
        <span className="lbl">{f.label}<Help text={f.help} /></span>
        <div className="chips">
          {(f.options ?? []).map((o) => {
            const on = cur.includes(String(o.value));
            return <button key={String(o.value)} type="button" className={`chip ${on ? "on" : ""}`} aria-pressed={on}
                           onClick={() => onChange(f.key, on ? cur.filter((x) => x !== o.value) : [...cur, String(o.value)])}>{o.label}</button>;
          })}
        </div>
      </div>
    );
  }
  return null;
}

const ruleOk = (r: Rule, country: string, rate: string) => String(r[country] ?? "").trim() !== "" && Number(r[rate]) > 0;
const cellNum = (v: Rule[string]): number | null => (typeof v === "number" ? v : typeof v === "string" ? parseDecimal(v) ?? null : null);

/** Tabela reguł cen szacunkowych (stawka EUR/LDM i minimum dla kraju załadunku / rozładunku, z wyjątkami tras). */
function RulesEditor({ settings, onRules }: { settings: SimSettings; onRules: (r: Rule[]) => void }) {
  const [c0, c1, c2, c3, c4, c5, c6] = settings.rule_columns;
  const rules = settings.rules;
  const set = (i: number, col: string, v: string | number | boolean | null) => onRules(rules.map((r, j) => (j === i ? { ...r, [col]: v } : r)));
  return (
    <div className="rules">
      <div className="rules-scroll">
        <table className="mini">
          <thead><tr><th>Akt.</th><th>Reguła</th><th>Kierunek</th><th>Kraj</th><th>EUR/LDM</th><th>Min. EUR</th><th>Wyjątki</th><th /></tr></thead>
          <tbody>
            {rules.map((r, i) => (
              <tr key={i} className={ruleOk(r, c3, c4) ? "" : "incomplete"} title={ruleOk(r, c3, c4) ? undefined : "Wiersz pominięty w obliczeniach: uzupełnij kraj i stawkę EUR/LDM."}>
                <td><input type="checkbox" checked={Boolean(r[c0])} onChange={(e) => set(i, c0, e.target.checked)} aria-label="Aktywna" /></td>
                <td><input value={String(r[c1] ?? "")} onChange={(e) => set(i, c1, e.target.value)} aria-label="Nazwa reguły" /></td>
                <td><select value={String(r[c2] ?? "")} onChange={(e) => set(i, c2, e.target.value)} aria-label="Kierunek">
                  {settings.rule_directions.map((d) => <option key={d}>{d}</option>)}</select></td>
                <td><input value={String(r[c3] ?? "")} placeholder="np. BE,NL,DE" onChange={(e) => set(i, c3, e.target.value)} aria-label="Kraje" /></td>
                <td><NumInput min={0} max={100000} value={cellNum(r[c4])} onValue={(n) => set(i, c4, n)} aria-label="Stawka EUR/LDM" /></td>
                <td><NumInput min={0} value={cellNum(r[c5])} onValue={(n) => set(i, c5, n)} aria-label="Minimum EUR" /></td>
                <td><input value={String(r[c6] ?? "")} placeholder="np. GB>FR" onChange={(e) => set(i, c6, e.target.value)} aria-label="Wyjątki" /></td>
                <td><button className="icon-btn sm" title="Usuń regułę" onClick={() => onRules(rules.filter((_, j) => j !== i))}><Trash2 size={14} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button className="btn-sm" onClick={() => onRules([...rules, { [c0]: true, [c1]: "", [c2]: settings.rule_directions[0] ?? "", [c3]: "", [c4]: 0, [c5]: 0, [c6]: "" }])}>
        <Plus size={14} /> Dodaj regułę</button>
    </div>
  );
}

function Group({ g, settings, open, onToggle, onChange, onRules }: {
  g: SimGroup; settings: SimSettings; open: boolean; onToggle: () => void;
  onChange: (key: string, v: SettingValue) => void; onRules: (r: Rule[]) => void;
}) {
  const values = settings.values as Values;
  return (
    <section className={`sim-group ${open ? "open" : ""}`}>
      <button className="sim-group-head" onClick={onToggle} aria-expanded={open}>
        {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}<b>{g.title}</b>
        {g.shared && <span className="badge shared" title="Wspólne dla wszystkich kont i formatów">wspólne</span>}
      </button>
      {open && (
        <div className="sim-group-body">
          {g.note && <p className="small muted note">{g.note}</p>}
          {g.fields.map((f) => f.kind === "rules"
            ? <div key={f.key} className="sim-field"><span className="lbl">{f.label}<Help text={f.help} /></span><RulesEditor settings={settings} onRules={onRules} /></div>
            : <Field key={f.key} f={f} values={values} onChange={onChange} />)}
        </div>
      )}
    </section>
  );
}

export function SettingsPanel({ settings, saving, error, onChange, onRules, onCreateFormat, onDeleteFormat, canDelete, onHide }: {
  onHide: () => void;
  settings: SimSettings; saving: boolean; error: string;
  onChange: (changes: Record<string, unknown>) => void; onRules: (r: Rule[]) => void;
  onCreateFormat: (name: string) => void; onDeleteFormat: () => void; canDelete: boolean;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>(() => Object.fromEntries(settings.groups.map((g) => [g.id, g.open])));
  const [newName, setNewName] = useState("");
  return (
    <aside className="sim-settings" aria-label="Ustawienia">
      <div className="sim-settings-head">
        <h2>Ustawienia</h2>
        <span className="small muted" role="status">{error ? <span className="neg">{error}</span> : saving ? "Zapisywanie…" : "Zapisują się same"}</span>
        <button className="icon-btn sm sim-settings-hide" title="Ukryj ustawienia, żeby tabele miały więcej miejsca" aria-label="Ukryj ustawienia" onClick={onHide}><PanelLeftClose size={15} /></button>
      </div>
      {settings.groups.map((g) => (
        <Group key={g.id} g={g} settings={settings} open={!!open[g.id]} onToggle={() => setOpen((o) => ({ ...o, [g.id]: !o[g.id] }))}
               onChange={(k, v) => onChange({ [k]: v })} onRules={onRules} />
      ))}
      <section className="sim-group open">
        <div className="sim-group-body formats">
          <span className="lbl">Formaty ustawień</span>
          <p className="small muted note">Osobiste ustawienia wybranego formatu: <b>{settings.format}</b>. Nowy format zaczyna od bieżących wartości.</p>
          <div className="row">
            <input className="search" placeholder="Nazwa nowego formatu, np. Ania" value={newName} onChange={(e) => setNewName(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter" && newName.trim()) { onCreateFormat(newName.trim()); setNewName(""); } }} />
            <button className="btn-sm" disabled={!newName.trim()} onClick={() => { onCreateFormat(newName.trim()); setNewName(""); }}>Utwórz</button>
          </div>
          {canDelete && <button className="btn-sm danger" onClick={onDeleteFormat}><Trash2 size={14} /> Usuń format „{settings.format}”</button>}
        </div>
      </section>
    </aside>
  );
}
