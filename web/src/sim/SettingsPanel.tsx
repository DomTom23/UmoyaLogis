import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, HelpCircle, Plus, Trash2 } from "lucide-react";
import type { FieldWhen, Rule, SettingValue, SimField, SimGroup, SimSettings } from "./types";

type Values = Record<string, SettingValue>;

const active = (when: FieldWhen, values: Values) =>
  !when || (when.truthy !== undefined ? Boolean(values[when.key]) === when.truthy : values[when.key] === when.equals);

function Help({ text }: { text?: string }) {
  return text ? <span className="help" title={text} aria-label={text} role="img" tabIndex={0}><HelpCircle size={13} /></span> : null;
}

/** Pole liczbowe: wpisywana wartość zostaje tekstem do zatwierdzenia (bez skakania kursora po zapisie na serwerze). */
function NumberField({ f, value, disabled, onChange }: { f: SimField; value: number; disabled: boolean; onChange: (v: number) => void }) {
  const [text, setText] = useState(String(value));
  const focused = useRef(false);
  useEffect(() => { if (!focused.current) setText(String(value)); }, [value]);
  return (
    <label className={`sim-field ${disabled ? "off" : ""}`}>
      <span className="lbl">{f.label}<Help text={f.help} /></span>
      <span className="inp">
        <input type="number" value={text} min={f.min} max={f.max} step={f.step} disabled={disabled}
               onFocus={() => { focused.current = true; }}
               onBlur={() => { focused.current = false; setText(String(value)); }}
               onChange={(e) => { setText(e.target.value); const n = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(n)) onChange(f.int ? Math.round(n) : n); }} />
        {f.unit && <em>{f.unit}</em>}
      </span>
    </label>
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
const cellNum = (v: Rule[string]): string | number => (typeof v === "number" || typeof v === "string" ? v : "");

/** Tabela reguł cen szacunkowych (stawka EUR/LDM i minimum dla kraju załadunku / rozładunku, z wyjątkami tras). */
function RulesEditor({ settings, onRules }: { settings: SimSettings; onRules: (r: Rule[]) => void }) {
  const [c0, c1, c2, c3, c4, c5, c6] = settings.rule_columns;
  const rules = settings.rules;
  const set = (i: number, col: string, v: string | number | boolean | null) => onRules(rules.map((r, j) => (j === i ? { ...r, [col]: v } : r)));
  const num = (s: string) => (s === "" ? null : Number(s));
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
                <td><input type="number" min={0} value={cellNum(r[c4])} onChange={(e) => set(i, c4, num(e.target.value))} aria-label="Stawka EUR/LDM" /></td>
                <td><input type="number" min={0} value={cellNum(r[c5])} onChange={(e) => set(i, c5, num(e.target.value))} aria-label="Minimum EUR" /></td>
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

export function SettingsPanel({ settings, saving, error, onChange, onRules, onCreateFormat, onDeleteFormat, canDelete }: {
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
