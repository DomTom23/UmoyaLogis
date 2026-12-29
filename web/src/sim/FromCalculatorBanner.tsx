import { ArrowLeft, X } from "lucide-react";
import { plural } from "../format";
import type { FromCalculator } from "./types";

const place = (o: { country: string; postal: string } | null) => (o ? `${o.country} ${o.postal}` : "—");
const when = (iso: string | null) => (iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)} ${iso.slice(11, 16)}` : "");

/** Praca na podstawie wariantu z Kalkulatora: co zostało przekazane i co robić dalej (nowe oferty → ranking → trasa powrotna). */
export function FromCalculatorBanner({ info, nBase, onGo, onCalculator, onClose }: {
  info: FromCalculator; nBase: number; onGo: (s: "dane" | "zlecenia" | "ltl") => void; onCalculator: () => void; onClose: () => void;
}) {
  const ret = info.mode === "return";
  return (
    <div className="alert info from-calc" role="status" aria-label="Praca na podstawie trasy z Kalkulatora">
      <div className="from-calc-text">
        <b>{ret ? "Trasa powrotna" : "Praca na podstawie trasy"} z Kalkulatora: {info.route}{info.variant ? ` (${info.variant})` : ""}{info.vehicle ? `, ${info.vehicle}` : ""}.</b>{" "}
        {ret
          ? <>Start w miejscu ostatniego rozładunku ({place(info.origin)}){info.start_at ? `, wyjazd ${when(info.start_at)}` : ""}; powrót do {place(info.return_to)} jest w kosztach każdego wariantu.
              Wklej oferty z okolicy i sprawdź ranking w zakładce „Warianty”.</>
          : <>{info.orders.length} {plural(info.orders.length, "zlecenie", "zlecenia", "zleceń")} z trasy ({info.orders.join(", ")}) {info.orders.length === 1 ? "jest" : "są"} obowiązkowe w każdym wariancie (zlecenia posiadane), start {place(info.origin)}
              {info.start_at ? `, wyjazd ${when(info.start_at)}` : ""}{info.return_to ? `, powrót do ${place(info.return_to)}` : ""}. Dołóż nowe oferty z giełdy w zakładce „Dane” - ranking dobierze do nich najlepsze zlecenia.</>}
      </div>
      <div className="from-calc-actions">
        <button className="btn-sm" onClick={() => onGo(nBase ? "ltl" : "dane")}>{nBase ? "Warianty" : "Wczytaj oferty"}</button>
        <button className="btn-sm" onClick={onCalculator}><ArrowLeft size={12} /> Wróć do Kalkulatora</button>
        <button className="icon-btn sm" onClick={onClose} aria-label="Zamknij informację"><X size={14} /></button>
      </div>
    </div>
  );
}
