import type { CategoryChoice, Trend } from "./types";

export type Lang = "en" | "tr";
type Four = readonly [string, string, string, string];

// Every fixed text of the page, in both languages. Names, buildings and notes of places are data.
export type Strings = {
  tagline: string;
  loading: string;
  leastBusy: string;
  noReports: string;
  beFirst: string;
  unreachable: string;
  reportFailed: string;
  moreInfo: string;
  queueWords: Four;
  crowdWords: Four;
  justNow: string;
  minAgo: (minutes: number) => string;
  reports: (count: number) => string;
  categories: Record<CategoryChoice, string>;
  trend: Record<Trend, string>;
  typicalDay: string;
  hideTypicalDay: string;
  loadingPattern: string;
  patternError: string;
  usuallyBusy: string;
  usuallyQuiet: string;
  bestTime: (hour: number) => string;
  nextShuttle: (time: string, minutes: number) => string;
  noShuttleTime: string;
  helper: Record<"newcomer" | "helper" | "hero", string>;
  helperLine: (level: string, count: number) => string;
  watch: string;
  unwatch: string;
  nowQuiet: (name: string) => string;
  language: string; // on the button: the language it switches to
  reportHow: (name: string) => string;
  meter: (name: string) => string;
};

const hh = (hour: number) => String(hour).padStart(2, "0");

const en: Strings = {
  tagline: "How busy is campus right now? Tap what you see to help others.",
  loading: "Loading locations…",
  leastBusy: "Least busy now",
  noReports: "No recent reports",
  beFirst: "No recent reports yet. Be the first to report.",
  unreachable: "The backend cannot be reached.",
  reportFailed: "Could not send your report. Try again.",
  moreInfo: "More info",
  queueWords: ["No line", "Short", "Long", "Very long"],
  crowdWords: ["Plenty of space", "Some space", "Busy", "Full"],
  justNow: "just now",
  minAgo: (minutes) => `${minutes} min ago`,
  reports: (count) => `${count} ${count === 1 ? "report" : "reports"}`,
  categories: {
    all: "All", dining: "Dining", markets: "Markets", study: "Study",
    sports: "Sports", services: "Services", shuttle: "Shuttle",
  },
  trend: { busier: "Getting busier", quieter: "Getting quieter", steady: "Steady" },
  typicalDay: "Typical day",
  hideTypicalDay: "Hide typical day",
  loadingPattern: "Loading…",
  patternError: "Could not load the typical day.",
  usuallyBusy: "Usually busy now",
  usuallyQuiet: "Usually quiet now",
  bestTime: (hour) => `Best time: ${hh(hour)}:00`,
  nextShuttle: (time, minutes) => `Next shuttle ${time} (in ${minutes} min)`,
  noShuttleTime: "No shuttle time available",
  helper: { newcomer: "Newcomer", helper: "Helper", hero: "Queue Hero" },
  helperLine: (level, count) => `${level} · ${count} ${count === 1 ? "report" : "reports"} sent`,
  watch: "Watch",
  unwatch: "Stop watching",
  nowQuiet: (name) => `${name} is now quiet`,
  language: "Türkçe",
  reportHow: (name) => `Report how busy ${name} is`,
  meter: (name) => `Busyness of ${name}`,
};

const tr: Strings = {
  tagline: "Kampüs şu an ne kadar kalabalık? Gördüğünü işaretle, diğerlerine yardım et.",
  loading: "Yerler yükleniyor…",
  leastBusy: "Şu an en az kalabalık",
  noReports: "Yeni bildirim yok",
  beFirst: "Henüz yeni bildirim yok. İlk bildiren sen ol.",
  unreachable: "Sunucuya ulaşılamıyor.",
  reportFailed: "Bildirimin gönderilemedi. Tekrar dene.",
  moreInfo: "Daha fazla bilgi",
  queueWords: ["Sıra yok", "Kısa", "Uzun", "Çok uzun"],
  crowdWords: ["Bol yer var", "Biraz yer var", "Kalabalık", "Dolu"],
  justNow: "şimdi",
  minAgo: (minutes) => `${minutes} dk önce`,
  reports: (count) => `${count} bildirim`,
  categories: {
    all: "Hepsi", dining: "Yemek", markets: "Market", study: "Çalışma",
    sports: "Spor", services: "Hizmetler", shuttle: "Servis",
  },
  trend: { busier: "Kalabalıklaşıyor", quieter: "Sakinleşiyor", steady: "Sabit" },
  typicalDay: "Tipik gün",
  hideTypicalDay: "Tipik günü gizle",
  loadingPattern: "Yükleniyor…",
  patternError: "Tipik gün yüklenemedi.",
  usuallyBusy: "Genelde bu saatte kalabalık",
  usuallyQuiet: "Genelde bu saatte sakin",
  bestTime: (hour) => `En iyi saat: ${hh(hour)}:00`,
  nextShuttle: (time, minutes) => `Sonraki servis ${time} (${minutes} dk sonra)`,
  noShuttleTime: "Servis saati bulunamadı",
  helper: { newcomer: "Yeni", helper: "Yardımcı", hero: "Sıra Kahramanı" },
  helperLine: (level, count) => `${level} · ${count} bildirim gönderdin`,
  watch: "Takip et",
  unwatch: "Takibi bırak",
  nowQuiet: (name) => `${name} şu an sakin`,
  language: "English",
  reportHow: (name) => `${name} ne kadar kalabalık, bildir`,
  meter: (name) => `${name} yoğunluğu`,
};

export const STRINGS: Record<Lang, Strings> = { en, tr };
