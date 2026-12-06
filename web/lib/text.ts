/** Helpers for editing lists in plain text boxes (one item per line). */
export const toLines = (xs: string[]) => xs.join("\n");
export const fromLines = (s: string) =>
  s.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);

/** "Name: mark" lines <-> [{name, mark}] (the last colon splits, so names may contain colons). */
export function toPairs<T extends Record<string, string>>(xs: T[], a: keyof T, b: keyof T): string {
  return xs.map((x) => (x[b] ? `${x[a]}: ${x[b]}` : `${x[a]}`)).join("\n");
}
export function fromPairs(s: string, a: string, b: string): Record<string, string>[] {
  return fromLines(s).map((line) => {
    const i = line.lastIndexOf(":");
    return i > 0 ? { [a]: line.slice(0, i).trim(), [b]: line.slice(i + 1).trim() } : { [a]: line, [b]: "" };
  });
}

/** Comma or newline separated words. */
export const fromWords = (s: string) =>
  s.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
