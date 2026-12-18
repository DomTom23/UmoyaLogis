import { useState, type ReactNode } from "react";

const KEY = "ltl_sim_folds";
const readFolds = (): Record<string, boolean> => { try { return JSON.parse(localStorage.getItem(KEY) || "{}") as Record<string, boolean>; } catch { return {}; } };

/** Moduł ekranu wariantów: karta z tytułem; ``fold`` = zwijany (stan otwarcia pamiętany w przeglądarce, ``defaultOpen`` = stan początkowy). */
export function Mod({ id, title, className = "", fold = false, defaultOpen = false, actions, children }: {
  id: string; title: string; className?: string; fold?: boolean; defaultOpen?: boolean; actions?: ReactNode; children: ReactNode;
}) {
  const [open, setOpen] = useState(() => readFolds()[id] ?? defaultOpen);
  if (fold) {
    return (
      <details className={`card vmod vmod-fold ${className}`} data-mod={id} open={open}
               onToggle={(e) => { const o = (e.currentTarget as HTMLDetailsElement).open; setOpen(o); try { localStorage.setItem(KEY, JSON.stringify({ ...readFolds(), [id]: o })); } catch { /* pamięć przeglądarki niedostępna */ } }}>
        <summary>{title}</summary>
        <div className="vm-body">{open && children}</div>          {/* zamknięty moduł nie rysuje treści (duża tabela, powtórzone pola) */}
      </details>
    );
  }
  return (
    <section className={`card vmod ${className}`} data-mod={id} aria-label={title}>
      <header className="vm-head"><h4>{title}</h4>{actions}</header>
      <div className="vm-body">{children}</div>
    </section>
  );
}
