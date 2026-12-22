/** Filtrowanie po kodach pocztowych jak w Symulatorze (Streamlit): „DE 20, FR 77” = początek kodu z krajem lub bez. */
const squash = (s: unknown) => String(s ?? "").toUpperCase().replace(/[^\p{L}\p{N}]/gu, "");
export const parseCodes = (text: string): string[] => text.replace(/[;\n]/g, ",").split(",").map(squash).filter(Boolean);
export const codeMatch = (country: unknown, postal: unknown, codes: string[]): boolean =>
  !codes.length || codes.some((c) => (squash(country) + squash(postal)).startsWith(c) || squash(postal).startsWith(c));
