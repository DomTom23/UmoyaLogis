import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { simApi } from "../api";
import type { Rule, SettingValue, SimSettings } from "./types";

interface Draft { values: Record<string, unknown>; rules?: Rule[] }
const EMPTY: Draft = { values: {} };

/**
 * Ustawienia Symulatora: wartości z serwera + niezapisane jeszcze zmiany (``draft``), które pokazujemy od razu.
 * Zmiany zapisują się same po krótkiej przerwie w edycji; serwer zwraca wartości po walidacji (np. poziom duplikatów
 * ustawia szczegóły), a ``rev`` rośnie po każdym zapisie, żeby wyniki zależne od ustawień policzyły się od nowa.
 */
export function useSimSettings(fmt: string, enabled: boolean) {
  const qc = useQueryClient();
  const key = ["sim-settings", fmt];
  const query = useQuery({ queryKey: key, queryFn: () => simApi.settings(fmt || undefined), enabled, staleTime: 30000 });
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const draftRef = useRef<Draft>(EMPTY);
  const timer = useRef<number | undefined>(undefined);
  const [saving, setSaving] = useState(false);
  const [rev, setRev] = useState(0);
  const [error, setError] = useState("");

  const flush = useCallback(async () => {
    const sent = draftRef.current;
    if (!Object.keys(sent.values).length && !sent.rules) return;
    setSaving(true);
    try {
      const res = await simApi.saveSettings(fmt || undefined, sent.values, sent.rules);
      qc.setQueryData(key, res);
      // zmiany wprowadzone w trakcie zapisu zostają w szkicu
      const rest: Draft = { values: {}, rules: draftRef.current.rules === sent.rules ? undefined : draftRef.current.rules };
      for (const [k, v] of Object.entries(draftRef.current.values)) if (sent.values[k] !== v) rest.values[k] = v;
      draftRef.current = rest; setDraft(rest); setError("");
      setRev((r) => r + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setSaving(false); }
  }, [fmt, qc]);                                  // eslint-disable-line react-hooks/exhaustive-deps

  const change = useCallback((values: Record<string, unknown>, rules?: Rule[]) => {
    const next: Draft = { values: { ...draftRef.current.values, ...values }, rules: rules ?? draftRef.current.rules };
    draftRef.current = next; setDraft(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, 600);
  }, [flush]);

  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => { draftRef.current = EMPTY; setDraft(EMPTY); }, [fmt]);       // inny format = inne ustawienia

  const settings: SimSettings | undefined = query.data && {
    ...query.data, values: { ...query.data.values, ...(draft.values as Record<string, SettingValue>) }, rules: draft.rules ?? query.data.rules,
    import: { ...query.data.import, ...(draft.values as Partial<SimSettings["import"]>) },
  };
  // podpis ustawień po zapisie na serwerze: zmienia się tylko, gdy zmieniły się wartości wpływające na wyniki (nie np. punkt startu)
  const serverSig = query.data ? JSON.stringify([query.data.values, query.data.rules, query.data.import.opt_online]) : "";
  return { settings, change, saving, rev, serverSig, error, flushNow: flush, loading: query.isLoading, reload: () => qc.invalidateQueries({ queryKey: key }) };
}
