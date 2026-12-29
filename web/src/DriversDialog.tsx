import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, Users, X } from "lucide-react";
import { api } from "./api";

/** „Kierowcy”: lista kierowców, których wybiera się z listy rozwijanej na trasie. Usunięcie z listy nie zmienia tras, na których kierowca już jest. */
export function DriversDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["drivers"], queryFn: () => api.drivers() });
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["drivers"] }); qc.invalidateQueries({ queryKey: ["config"] }); };
  const add = useMutation({ mutationFn: (n: string) => api.addDriver(n), onSuccess: () => { setName(""); setError(""); refresh(); }, onError: (e: Error) => setError(e.message) });
  const del = useMutation({ mutationFn: (id: number) => api.removeDriver(id), onSuccess: refresh, onError: (e: Error) => setError(e.message) });
  const drivers = list.data?.drivers ?? [];
  return (
    <div className="modal-shade" onClick={onClose}>
      <div className="modal drivers-dialog" role="dialog" aria-modal="true" aria-label="Kierowcy" onClick={(e) => e.stopPropagation()}>
        <header><h2><Users size={18} /> Kierowcy</h2><button className="icon-btn" onClick={onClose} aria-label="Zamknij"><X size={18} /></button></header>
        <p className="small muted">Kierowcę wybierasz z listy rozwijanej w kolumnie „Kierowca” przy każdej trasie. Gdy poprzednia trasa tego auta kończy się dnia, w którym zaczyna się następna,
          dniówka kierowcy jest naliczona raz - chyba że na tych trasach wybrano dwóch różnych kierowców.</p>
        <form className="drivers-add" onSubmit={(e) => { e.preventDefault(); if (name.trim()) add.mutate(name.trim()); }}>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="Imię i nazwisko kierowcy" aria-label="Nowy kierowca" />
          <button className="btn primary" type="submit" disabled={!name.trim() || add.isPending}>Dodaj</button>
        </form>
        {error && <div className="alert warn" role="alert">{error}</div>}
        <ul className="drivers-list" aria-label="Lista kierowców">
          {drivers.map((d) => (
            <li key={d.id}><span>{d.name}</span>
              <button className="icon-btn" onClick={() => del.mutate(d.id)} aria-label={`Usuń kierowcę ${d.name} z listy`} title="Zdejmuje z listy wyboru (trasy zachowują jego nazwę)"><Trash2 size={15} /></button></li>
          ))}
          {!drivers.length && <li className="empty">{list.isLoading ? "Wczytywanie…" : "Brak kierowców - dodaj pierwszego."}</li>}
        </ul>
        <footer><button className="btn primary" onClick={onClose}>Gotowe</button></footer>
      </div>
    </div>
  );
}
