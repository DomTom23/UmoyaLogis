import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { simApi } from "../api";
import type { Workspace } from "./types";

export const EMPTY_WORKSPACE: Workspace = {
  base: [], removed: [], banned: [], sources: [], reparsable: true, fx: null, points: [], startManual: false, startAt: "",
  owned: [], fixed: [], fixedApplied: [], checked: [], manual: [], vias: {}, returnTo: null, fromCalculator: null,
};

/**
 * Stan roboczy Symulatora (wczytane oferty, usunięcia, punkty dodatkowe) zapisywany na serwerze, osobno dla każdego formatu ustawień.
 * Dzięki temu przeżywa odświeżenie strony, nową kartę i inne urządzenie tego samego konta. Zapis jest odroczony (po krótkiej przerwie
 * w edycji) i dokańczany przy zamykaniu karty; zmianę zrobioną w innej karcie przyjmujemy po powrocie do okna, jeśli nie mamy
 * własnych niezapisanych zmian (``rev`` = wersja zapisu).
 */
export function useWorkspace(fmt: string, enabled: boolean) {
  const query = useQuery({ queryKey: ["sim-ws", fmt], queryFn: () => simApi.workspace(fmt || undefined), enabled, staleTime: 0, refetchOnWindowFocus: true });
  const [ws, setWs] = useState<Workspace | null>(null);
  const [dataRev, setDataRev] = useState(0);              // rośnie, gdy zmieniają się dane wpływające na wyniki (nie np. punkt startu)
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const latest = useRef<Workspace | null>(null);
  const dirty = useRef(false);
  const rev = useRef<string | undefined>(undefined);
  const timer = useRef<number | undefined>(undefined);
  const fmtRef = useRef(fmt);

  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (!dirty.current || !latest.current) return;
    const data = latest.current;
    dirty.current = false;
    setSaving(true);
    try {
      const res = await simApi.saveWorkspace(fmtRef.current || undefined, data);
      rev.current = res.rev; setSaveError("");
    } catch (e) {
      dirty.current = true; setSaveError(e instanceof Error ? e.message : String(e));
    } finally { setSaving(false); }
  }, []);

  // przełączenie formatu: dokończ zapis poprzedniego i zacznij od stanu nowego
  useEffect(() => {
    void flush();
    fmtRef.current = fmt; latest.current = null; rev.current = undefined; dirty.current = false; setWs(null);
  }, [fmt, flush]);

  useEffect(() => {
    const d = query.data;
    if (!d || dirty.current) return;
    if (d.rev && d.rev === rev.current && latest.current) return;                  // to nasz własny zapis
    rev.current = d.rev;
    const next = { ...EMPTY_WORKSPACE, ...d } as Workspace;
    latest.current = next; setWs(next); setDataRev((r) => r + 1);
  }, [query.data]);

  useEffect(() => {
    const onHide = () => { if (dirty.current && latest.current) simApi.saveWorkspaceOnExit(fmtRef.current || undefined, latest.current); };
    window.addEventListener("pagehide", onHide);
    return () => { window.removeEventListener("pagehide", onHide); void flush(); };
  }, [flush]);

  const update = useCallback((patch: Partial<Workspace> | ((p: Workspace) => Partial<Workspace>), affectsResults = true) => {
    const cur = latest.current ?? EMPTY_WORKSPACE;
    const next = { ...cur, ...(typeof patch === "function" ? patch(cur) : patch) };
    latest.current = next; dirty.current = true; setWs(next);
    if (affectsResults) setDataRev((r) => r + 1);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), 700);
  }, [flush]);

  return { ws, loading: query.isLoading || (enabled && ws === null), update, dataRev, saving, saveError, flushNow: flush };
}
