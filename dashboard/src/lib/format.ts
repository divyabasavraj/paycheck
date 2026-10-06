// Indian number format, as the apps and the bot write it: ₹1,23,456 (paise only when there are some).
export function rupees(value: string | number | null | undefined): string {
  const n = Number(value ?? 0);
  const sign = n < 0 ? "-" : "";
  const [whole, paise] = Math.abs(n).toFixed(2).split(".");
  const head = whole.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  const digits = head ? `${head},${whole.slice(-3)}` : whole;
  return `${sign}₹${digits}${paise !== "00" ? `.${paise}` : ""}`;
}

export function count(n: number): string {
  return n.toLocaleString("en-IN");
}

export function percent(rate: string | number): string {
  return `${Math.round(Number(rate) * 100)}%`;
}

const LOCALES = { en: "en-IN", hi: "hi-IN", bn: "bn-IN", kn: "kn-IN" } as const;

// "Tue 23 Sep" in the worker's language, digits kept Western like the apps.
export function day(iso: string, language: keyof typeof LOCALES = "en", year = false, weekday = true): string {
  const d = new Date(`${iso}T00:00:00`);
  return d.toLocaleDateString(`${LOCALES[language]}-u-nu-latn`, {
    ...(weekday ? { weekday: "short" } : {}),
    day: "numeric",
    month: "short",
    ...(year ? { year: "numeric" } : {}),
  });
}

export function title(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
