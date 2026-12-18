/** Zafixowane zlecenia (dawniej „przypięte”): obowiązkowe w każdym wariancie po „Ponów obliczenia”; pamiętane w stanie roboczym razem ze statusem. */
export type FixedState = "applied" | "pending" | "release";

/** Status zafixowanego zlecenia względem ostatniego wyszukiwania: ``applied`` = obowiązkowe w rankingu, ``pending`` = zafixowane, ale ranking jeszcze go nie uwzględnia,
 *  ``release`` = odfixowane, ale ranking nadal trzyma je jako obowiązkowe (do zwolnienia po „Ponów obliczenia”). ``null`` = nie jest zafixowane. */
export const fixedState = (id: string, fixed: string[], applied: string[]): FixedState | null =>
  fixed.includes(id) ? (applied.includes(id) ? "applied" : "pending") : applied.includes(id) ? "release" : null;

export const FIXED_LABEL: Record<FixedState, string> = {
  applied: "zafixowane · obowiązkowe",
  pending: "zafixowane · czeka na „Ponów obliczenia”",
  release: "do zwolnienia po „Ponów obliczenia”",
};
