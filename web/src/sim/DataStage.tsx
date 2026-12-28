import { useRef, useState } from "react";
import { ClipboardPaste, FilePlus2, Plus, Search, Trash2 } from "lucide-react";
import type { ParseResult, SimSettings } from "./types";

export interface Upload { name: string; data: string }

const toBase64 = (f: File) => new Promise<string>((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result).split(",")[1] ?? "");
  r.onerror = () => reject(r.error);
  r.readAsDataURL(f);
});

export function DataStage({ settings, busy, hasData, report, onChangeImport, onSubmit, onExample, onClear }: {
  settings: SimSettings; busy: boolean; hasData: boolean; report: ParseResult | null;
  onChangeImport: (changes: Record<string, unknown>) => void;
  onSubmit: (text: string, files: Upload[], append: boolean) => Promise<boolean>;
  onExample: () => Promise<string>; onClear: () => void;
}) {
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const imp = settings.import;
  const nothing = !text.trim() && files.length === 0;

  const submit = async (append: boolean) => {
    const uploads = await Promise.all(files.map(async (f) => ({ name: f.name, data: await toBase64(f) })));
    if (await onSubmit(text, uploads, append)) { setText(""); setFiles([]); if (input.current) input.current.value = ""; }
  };

  return (
    <div className="card sim-data">
      <div className="card-head"><div><h2 className="h2">Dane z giełdy</h2>
        <p className="small muted">Wklej tekst z Timocom lub Trans.eu i/lub dodaj pliki. Format jest rozpoznawany automatycznie.</p></div></div>
      <div className="sim-data-grid">
        <label className="field">Wklejone oferty
          <textarea rows={11} value={text} onChange={(e) => setText(e.target.value)} placeholder="Wklej tutaj skopiowane oferty (Ctrl+V)…" spellCheck={false} />
        </label>
        <div className="field">Pliki (txt, csv, tsv, xlsx)
          <div className="dropzone">
            <span className="btn-sm pick-files" aria-hidden="true"><FilePlus2 size={14} /> Wybierz pliki</span>
            <input ref={input} type="file" multiple accept=".txt,.csv,.tsv,.xlsx,.xls" aria-label="Pliki z ofertami"
                   onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
            <p className="small muted">Kliknij albo upuść pliki tutaj. Wklejony tekst i pliki są łączone; każde źródło może mieć inny format.</p>
            {files.length > 0 && <ul className="small files">{files.map((f) => <li key={f.name}><FilePlus2 size={13} /> {f.name}</li>)}</ul>}
          </div>
          <div className="sim-checks">
            <label className="sim-check"><input type="checkbox" checked={imp.opt_online} onChange={(e) => onChangeImport({ opt_online: e.target.checked })} />
              <span>Ustal położenie kodów pocztowych przez internet</span></label>
            <label className="sim-check"><input type="checkbox" checked={imp.opt_drop} onChange={(e) => onChangeImport({ opt_drop: e.target.checked })} />
              <span>Pomiń oferty bez ceny</span></label>
            <label className="sim-check"><input type="checkbox" checked={imp.opt_history} onChange={(e) => onChangeImport({ opt_history: e.target.checked })} />
              <span>Zapisz oferty w historii</span></label>
          </div>
        </div>
      </div>
      <div className="sim-actions">
        <button className="btn primary" disabled={busy || nothing} onClick={() => submit(false)}
                title="Zastępuje dotychczas wczytane zlecenia tymi z pola i plików."><Search size={16} /> Szukaj doładunków</button>
        <button className="btn" disabled={busy || nothing || !hasData} onClick={() => submit(true)}
                title="Zostawia zlecenia, które już są (z Twoimi poprawkami), dodaje nowe oferty i szuka od nowa dla wszystkich. Powtórzenia są pomijane.">
          <Plus size={16} /> Dopisz do wczytanych</button>
        <button className="btn" disabled={busy} onClick={async () => setText(await onExample())}><ClipboardPaste size={16} /> Wczytaj przykład</button>
        <button className="btn" disabled={busy || (!hasData && nothing)} onClick={() => { onClear(); setText(""); setFiles([]); }}><Trash2 size={16} /> Wyczyść</button>
      </div>
      {!hasData && !report && (
        <details className="card sim-fold how-it-works" open>
          <summary>Jak to działa</summary>
          <div className="sim-fold-body"><ol className="small">
            <li><b>Wklej oferty</b> z giełdy (lub kliknij „Wczytaj przykład”) i naciśnij <b>Szukaj doładunków</b>.</li>
            <li><b>Sprawdź zlecenia</b> - popraw błędy, uzupełnij brakujące ceny. Poprawki zapisują się w bazie zleceń.</li>
            <li><b>Podaj start pojazdu</b> (kod pocztowy) i ewentualne <b>punkty dodatkowe</b> - lub pomiń (na dole zakładki „Warianty”).</li>
            <li><b>Wybierz wariant</b> z listy najlepszych doładunków: jego trasa jest na mapie niebieska, pozostałe szare. Dopracuj ją, przeciągając fragment linii - koszty przeliczą się same.</li>
          </ol></div>
        </details>
      )}
      {report && (
        <div className="sim-report">
          {report.errors.map((e, i) => <div key={i} className="alert warn">{e}</div>)}
          {report.empty && <div className="alert warn">{report.empty}</div>}
          {report.report.map((r, i) => (
            <div key={i} className={`alert ${r.found ? "ok" : "warn"}`}>
              <b>{r.name}</b>: {r.empty ? "pusty" : `rozpoznano ${r.found} ofert`}{r.found && r.kept < r.found ? ` (w tym ${r.found - r.kept} powtórzeń z innych źródeł pominięto, zostało ${r.kept})` : ""}.
              {!r.empty && r.found === 0 && <> Potrzebne są kraj i kod pocztowy załadunku oraz rozładunku każdej oferty (np. „DE 20095 Hamburg”); w arkuszu pomagają nagłówki kolumn
                (Kraj zał., Kod zał., Kraj rozł., Kod rozł., Data, Waga, LDM, Cena).</>}
            </div>
          ))}
          {report.note && <div className="alert info">{report.note}</div>}
          {report.recorded && <div className="small muted">Historia ofert: {report.recorded.new} nowych, {report.recorded.repeated} powtórzonych.</div>}
        </div>
      )}
    </div>
  );
}
