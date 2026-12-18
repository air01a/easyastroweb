// Saisie et affichage de coordonnées équatoriales (AD en heures, Déc en degrés).
// Module sans import : il est testé directement par `node --test`.

/** "12:34:56.7", "12h34m56s", "12 34 56", "12.58" → [signe, valeur décimale] ; null si illisible. */
function parseSexagesimal(text: string): [number, number] | null {
  let s = (text ?? '').trim();
  if (!s) return null;
  let sign = 1;
  if (s.startsWith('-') || s.startsWith('−')) { sign = -1; s = s.slice(1); }
  else if (s.startsWith('+')) s = s.slice(1);
  // Unités et séparateurs → espaces (la virgule reste le séparateur décimal).
  s = s.replace(/[hHmMsS°′″'":]/g, ' ').trim();
  const parts = s.split(/\s+/).filter(Boolean);
  if (parts.length < 1 || parts.length > 3) return null;
  const values = parts.map((p) => (/^\d+(?:[.,]\d+)?$/.test(p) ? Number(p.replace(',', '.')) : NaN));
  if (values.some((v) => !Number.isFinite(v))) return null;
  if (values.slice(1).some((v) => v >= 60)) return null;
  const [a, b = 0, c = 0] = values;
  return [sign, a + b / 60 + c / 3600];
}

/** Ascension droite en heures, dans [0, 24). */
export function parseRa(text: string): number | null {
  const parsed = parseSexagesimal(text);
  if (!parsed || parsed[0] < 0) return null;
  return parsed[1] < 24 ? parsed[1] : null;
}

/** Déclinaison en degrés, dans [-90, 90]. Le signe vaut aussi pour un degré nul (-00:30:00). */
export function parseDec(text: string): number | null {
  const parsed = parseSexagesimal(text);
  if (!parsed) return null;
  const value = parsed[0] * parsed[1];
  return Math.abs(value) <= 90 ? value : null;
}

/** Découpe une valeur positive en unités / minutes / secondes arrondies à la seconde. */
function split(value: number): [number, number, number] {
  const total = Math.round(value * 3600);
  return [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60];
}

const pad = (n: number) => String(n).padStart(2, '0');

export function formatRa(hours: number): string {
  const [h, m, s] = split(((hours % 24) + 24) % 24);
  return `${pad(h % 24)}h${pad(m)}m${pad(s)}s`;
}

export function formatDec(degrees: number): string {
  const [d, m, s] = split(Math.abs(degrees));
  return `${degrees < 0 ? '-' : '+'}${pad(d)}°${pad(m)}′${pad(s)}″`;
}
