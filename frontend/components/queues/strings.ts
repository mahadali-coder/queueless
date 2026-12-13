import type { BadgeId, CategoryChoice, LevelName, Reason, Trend } from "./types";

export type Lang = "en" | "tr";
type Four = readonly [string, string, string, string];
type About = { title: string; intro: string; sections: { heading: string; items: string[] }[] };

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
  // the menu, the footer, the account pages
  navPlaces: string;
  navInsights: string;
  navLeaderboard: string;
  signIn: string;
  signUp: string;
  signOut: string;
  footerUniversity: string;
  footerLibrary: string;
  footerShuttle: string;
  footerStatus: string;
  footerNote: string;
  nickname: string;
  password: string;
  createAccount: string;
  signInTitle: string;
  signUpTitle: string;
  signUpRules: string;
  haveAccount: string;
  noAccount: string;
  errorWrong: string;
  errorLocked: string;
  errorTaken: string;
  errorInvalid: string;
  errorGeneric: string;
  // reporting, points and levels
  signInToReport: string;
  waitToReport: (seconds: number) => string;
  earnedLine: (points: number, reasons: Reason[]) => string;
  levelNames: Record<LevelName, string>;
  pointsLabel: (points: number) => string;
  nextLevel: (points: number, name: string) => string;
  topLevel: string;
  streakLabel: (days: number) => string;
  reportsSent: (count: number) => string;
  badgesTitle: string;
  badges: Record<BadgeId, { name: string; how: string }>;
  notSignedIn: string;
  signOutFailed: string;
  // the leaderboard, the insights, the pulse, the tips
  leaderboardTitle: string;
  thisWeek: string;
  allTime: string;
  noPointsYet: string;
  you: string;
  insightsTitle: string;
  insightsIntro: string;
  busiestAround: (hour: number) => string;
  quietestAround: (hour: number) => string;
  bestTimeToGo: (hour: number) => string;
  notEnoughReports: string;
  pulseTitle: string;
  pulseReporting: (reporting: number, places: number) => string;
  tips: Record<"go_now" | "wait" | "other", string>;
  share: string;
  copied: string;
  shareText: (name: string, status: string) => string;
  // search, sort, refresh, the page of a place, the about page, the profile
  search: string;
  noMatch: string;
  sortLabel: string;
  sortDefault: string;
  sortLeastBusy: string;
  refresh: string;
  updatedAt: (time: string) => string;
  skip: string;
  placeNotFound: string;
  backToPlaces: string;
  footerAbout: string;
  dailyGoal: (done: number, goal: number) => string;
  recentReports: string;
  noHistory: string;
  hoursAgo: (hours: number) => string;
  daysAgo: (days: number) => string;
  about: About;
  // better data, recovery, dark mode
  lowConfidence: string;
  mixedReports: string;
  waitLabel: string;
  waitChoice: (minutes: number) => string;
  aboutWait: (minutes: number) => string;
  themeLabel: string;
  forgotPassword: string;
  recoverTitle: string;
  recoveryCodeLabel: string;
  newPassword: string;
  recoverButton: string;
  errorRecoverWrong: string;
  errorRecoverInvalid: string;
  recoveryTitle: string;
  recoveryKeep: string;
  copyCode: string;
  codeCopied: string;
  continueLabel: string;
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
  navPlaces: "Places",
  navInsights: "Insights",
  navLeaderboard: "Leaderboard",
  signIn: "Sign in",
  signUp: "Sign up",
  signOut: "Sign out",
  footerUniversity: "Özyeğin University",
  footerLibrary: "Library hours",
  footerShuttle: "Shuttle hours",
  footerStatus: "System status",
  footerNote: "Reports come from students, so they can be wrong. QueueLess is a student project.",
  nickname: "Nickname",
  password: "Password",
  createAccount: "Create account",
  signInTitle: "Sign in",
  signUpTitle: "Create your account",
  signUpRules:
    "Nickname: 3 to 20 letters, digits, _ or -. Password: at least 8 characters. We ask for no email and no real name: use a nickname, not your real name. Your nickname is shown on the leaderboard.",
  haveAccount: "Have an account? Sign in",
  noAccount: "No account yet? Sign up",
  errorWrong: "Wrong nickname or password.",
  errorLocked: "Too many attempts. Try again in a few minutes.",
  errorTaken: "That nickname is taken.",
  errorInvalid: "Check the nickname and password rules.",
  errorGeneric: "Something went wrong. Try again.",
  signInToReport: "Sign in to report",
  waitToReport: (seconds) => `Please wait ${seconds} s before reporting this place again.`,
  earnedLine: (points, reasons) =>
    `+${points} points: ${reasons.map((r) => ({ report: "report", scout: "scout bonus", first_of_day: "first of the day", daily_goal: "daily goal" })[r]).join(", ")}`,
  levelNames: { newcomer: "Newcomer", helper: "Helper", regular: "Regular", hero: "Queue Hero", legend: "Legend" },
  pointsLabel: (points) => `${points} points`,
  nextLevel: (points, name) => `${points} points to ${name}`,
  topLevel: "Top level reached",
  streakLabel: (days) => `${days}-day streak`,
  reportsSent: (count) => `${count} ${count === 1 ? "report" : "reports"} sent`,
  badgesTitle: "Badges",
  badges: {
    first_report: { name: "First report", how: "Send your first report" },
    scout: { name: "Scout", how: "Be first at a quiet place 5 times" },
    early_bird: { name: "Early bird", how: "Report before 09:00" },
    lunch_rush: { name: "Lunch rush", how: "Report at a dining place on a weekday from 12:00 to 13:00" },
    explorer: { name: "Explorer", how: "Report in all six categories" },
    streak_3: { name: "3-day streak", how: "Report 3 days in a row" },
    streak_7: { name: "7-day streak", how: "Report 7 days in a row" },
    reports_50: { name: "50 reports", how: "Send 50 reports" },
  },
  notSignedIn: "You are not signed in.",
  signOutFailed: "Could not sign out. Try again.",
  leaderboardTitle: "Leaderboard",
  thisWeek: "This week",
  allTime: "All time",
  noPointsYet: "No points yet. Be the first!",
  you: "you",
  insightsTitle: "Insights",
  insightsIntro: "When is each kind of place busiest? Built from the reports of the last 28 days.",
  busiestAround: (hour) => `Busiest around ${hh(hour)}:00`,
  quietestAround: (hour) => `Quietest around ${hh(hour)}:00`,
  bestTimeToGo: (hour) => `Best time to go: around ${hh(hour)}:00`,
  notEnoughReports: "Not enough reports yet.",
  pulseTitle: "Campus pulse",
  pulseReporting: (reporting, places) => `${reporting} of ${places} places reporting`,
  tips: {
    go_now: "Go now: it is getting busier",
    wait: "Worth waiting: it is getting quieter",
    other: "Busy: try a quieter place",
  },
  share: "Share",
  copied: "Copied",
  shareText: (name, status) => `${name}: ${status} now, on QueueLess`,
  search: "Search places",
  noMatch: "No place matches",
  sortLabel: "Sort",
  sortDefault: "Default",
  sortLeastBusy: "Least busy first",
  refresh: "Refresh",
  updatedAt: (time) => `Updated ${time}`,
  skip: "Skip to content",
  placeNotFound: "Place not found",
  backToPlaces: "← Back to places",
  footerAbout: "About",
  dailyGoal: (done, goal) => `Today: ${done} of ${goal} places`,
  recentReports: "Recent reports",
  noHistory: "No reports yet.",
  hoursAgo: (hours) => `${hours} h ago`,
  daysAgo: (days) => `${days} d ago`,
  lowConfidence: "Low confidence",
  mixedReports: "Mixed reports",
  waitLabel: "Wait (optional)",
  waitChoice: (minutes) => `${minutes} min`,
  aboutWait: (minutes) => `About ${minutes} min wait`,
  themeLabel: "Dark mode",
  forgotPassword: "Forgot your password?",
  recoverTitle: "Recover your account",
  recoveryCodeLabel: "Recovery code",
  newPassword: "New password",
  recoverButton: "Set new password",
  errorRecoverWrong: "Wrong nickname or recovery code.",
  errorRecoverInvalid: "Check the nickname, the code and the password rules.",
  recoveryTitle: "Save your recovery code",
  recoveryKeep:
    "If you forget your password, this code is the only way back in. It is shown only this once, so keep it somewhere safe.",
  copyCode: "Copy code",
  codeCopied: "Copied",
  continueLabel: "Continue",
  about: {
    title: "About QueueLess",
    intro:
      "QueueLess helps Özyeğin University students see how busy campus places are right now, so they can pick the least busy place and skip the wait. It is a student project, and the reports come from students like you.",
    sections: [
      {
        heading: "How to use it",
        items: [
          "Open Places and look at the colour of a card: green is quiet, red is busy.",
          "Tap the level you see on a card to report it. You need an account to report.",
          "Use Least busy now at the top to find the best place right away.",
          "Star a place to watch it: the page tells you when it turns quiet.",
        ],
      },
      {
        heading: "Points and levels",
        items: [
          "A report earns 10 points.",
          "+5 when you are the first to report a quiet place (scout bonus).",
          "+5 for your first report of the day.",
          "+10 when you report 3 different places in one day (daily goal).",
          "Levels: Newcomer from 0, Helper from 50, Regular from 150, Queue Hero from 400, Legend from 1000 points.",
          "You can report each place once every 5 minutes, and up to 12 times an hour.",
        ],
      },
      {
        heading: "Badges",
        items: [
          "First report, Scout, Early bird, Lunch rush, Explorer, 3-day streak, 7-day streak and 50 reports. Your profile shows how to earn each one.",
        ],
      },
      {
        heading: "Privacy",
        items: [
          "You sign up with a nickname and a password. We never ask for an email or your real name.",
          "A report keeps only the place, the level and the time (and a weight). It has no field for who sent it.",
          "Your points, streak and badges are stored apart from the reports, with the place and the time but never the level. The person who runs the server holds the whole database and could still match the two by time: this is a student project, not a vault.",
          "Your nickname is shown on the leaderboard. Do not use your real name.",
          "Your language, your watched places and your session stay in your browser.",
        ],
      },
      {
        heading: "Where the information comes from",
        items: [
          "The places and their notes come from the university's own pages.",
          "Shuttle times are read live from the university's shuttle site.",
          "How busy a place is comes only from the reports of the last 30 minutes. Reports can be wrong.",
        ],
      },
    ],
  },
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
  navPlaces: "Yerler",
  navInsights: "Analizler",
  navLeaderboard: "Sıralama",
  signIn: "Giriş yap",
  signUp: "Kayıt ol",
  signOut: "Çıkış yap",
  footerUniversity: "Özyeğin Üniversitesi",
  footerLibrary: "Kütüphane saatleri",
  footerShuttle: "Servis saatleri",
  footerStatus: "Sistem durumu",
  footerNote: "Bildirimleri öğrenciler yapar, bu yüzden yanlış olabilir. QueueLess bir öğrenci projesidir.",
  nickname: "Takma ad",
  password: "Şifre",
  createAccount: "Hesap oluştur",
  signInTitle: "Giriş yap",
  signUpTitle: "Hesabını oluştur",
  signUpRules:
    "Takma ad: 3 ila 20 harf, rakam, _ veya -. Şifre: en az 8 karakter. E-posta ve gerçek ad istemiyoruz: gerçek adını değil, takma ad kullan. Takma adın sıralamada herkese görünür.",
  haveAccount: "Hesabın var mı? Giriş yap",
  noAccount: "Hesabın yok mu? Kayıt ol",
  errorWrong: "Takma ad veya şifre yanlış.",
  errorLocked: "Çok fazla deneme. Birkaç dakika sonra tekrar dene.",
  errorTaken: "Bu takma ad alınmış.",
  errorInvalid: "Takma ad ve şifre kurallarına bak.",
  errorGeneric: "Bir şeyler ters gitti. Tekrar dene.",
  signInToReport: "Bildirmek için giriş yap",
  waitToReport: (seconds) => `Bu yeri tekrar bildirmeden önce ${seconds} sn bekle.`,
  earnedLine: (points, reasons) =>
    `+${points} puan: ${reasons.map((r) => ({ report: "bildirim", scout: "keşif bonusu", first_of_day: "günün ilki", daily_goal: "günlük hedef" })[r]).join(", ")}`,
  levelNames: { newcomer: "Yeni", helper: "Yardımcı", regular: "Düzenli", hero: "Sıra Kahramanı", legend: "Efsane" },
  pointsLabel: (points) => `${points} puan`,
  nextLevel: (points, name) => `${name} için ${points} puan`,
  topLevel: "En üst seviyeye ulaştın",
  streakLabel: (days) => `${days} günlük seri`,
  reportsSent: (count) => `${count} bildirim gönderdin`,
  badgesTitle: "Rozetler",
  badges: {
    first_report: { name: "İlk bildirim", how: "İlk bildirimini gönder" },
    scout: { name: "Keşifçi", how: "Sakin bir yerde 5 kez ilk sen bildir" },
    early_bird: { name: "Erkenci", how: "09:00'dan önce bildir" },
    lunch_rush: { name: "Öğle kalabalığı", how: "Hafta içi 12:00-13:00 arası bir yemek yerini bildir" },
    explorer: { name: "Kâşif", how: "Altı kategorinin hepsinde bildir" },
    streak_3: { name: "3 günlük seri", how: "Üst üste 3 gün bildir" },
    streak_7: { name: "7 günlük seri", how: "Üst üste 7 gün bildir" },
    reports_50: { name: "50 bildirim", how: "50 bildirim gönder" },
  },
  notSignedIn: "Giriş yapmadın.",
  signOutFailed: "Çıkış yapılamadı. Tekrar dene.",
  leaderboardTitle: "Sıralama",
  thisWeek: "Bu hafta",
  allTime: "Tüm zamanlar",
  noPointsYet: "Henüz puan yok. İlk sen ol!",
  you: "sen",
  insightsTitle: "Analizler",
  insightsIntro: "Hangi yer ne zaman en kalabalık? Son 28 günün bildirimlerinden hazırlandı.",
  busiestAround: (hour) => `En kalabalık: ${hh(hour)}:00 civarı`,
  quietestAround: (hour) => `En sakin: ${hh(hour)}:00 civarı`,
  bestTimeToGo: (hour) => `Gitmek için en iyi zaman: ${hh(hour)}:00 civarı`,
  notEnoughReports: "Henüz yeterli bildirim yok.",
  pulseTitle: "Kampüs nabzı",
  pulseReporting: (reporting, places) => `${places} yerin ${reporting} tanesi bildiriyor`,
  tips: {
    go_now: "Şimdi git: kalabalıklaşıyor",
    wait: "Beklemeye değer: sakinleşiyor",
    other: "Kalabalık: daha sakin bir yer dene",
  },
  share: "Paylaş",
  copied: "Kopyalandı",
  shareText: (name, status) => `${name}: şu an ${status}, QueueLess'te`,
  search: "Yer ara",
  noMatch: "Eşleşen yer yok",
  sortLabel: "Sırala",
  sortDefault: "Varsayılan",
  sortLeastBusy: "Önce en sakin",
  refresh: "Yenile",
  updatedAt: (time) => `Güncellendi ${time}`,
  skip: "İçeriğe geç",
  placeNotFound: "Yer bulunamadı",
  backToPlaces: "← Yerlere dön",
  footerAbout: "Hakkında",
  dailyGoal: (done, goal) => `Bugün: ${goal} yerin ${done} tanesi`,
  recentReports: "Son bildirimler",
  noHistory: "Henüz bildirim yok.",
  hoursAgo: (hours) => `${hours} sa önce`,
  daysAgo: (days) => `${days} g önce`,
  lowConfidence: "Düşük güven",
  mixedReports: "Bildirimler karışık",
  waitLabel: "Bekleme (isteğe bağlı)",
  waitChoice: (minutes) => `${minutes} dk`,
  aboutWait: (minutes) => `Yaklaşık ${minutes} dk bekleme`,
  themeLabel: "Karanlık mod",
  forgotPassword: "Şifreni mi unuttun?",
  recoverTitle: "Hesabını kurtar",
  recoveryCodeLabel: "Kurtarma kodu",
  newPassword: "Yeni şifre",
  recoverButton: "Yeni şifreyi kaydet",
  errorRecoverWrong: "Takma ad veya kurtarma kodu yanlış.",
  errorRecoverInvalid: "Takma adı, kodu ve şifre kurallarını kontrol et.",
  recoveryTitle: "Kurtarma kodunu kaydet",
  recoveryKeep:
    "Şifreni unutursan hesabına dönmenin tek yolu bu koddur. Yalnızca bu kez gösterilir, güvenli bir yere kaydet.",
  copyCode: "Kodu kopyala",
  codeCopied: "Kopyalandı",
  continueLabel: "Devam",
  about: {
    title: "QueueLess hakkında",
    intro:
      "QueueLess, Özyeğin Üniversitesi öğrencilerinin kampüsteki yerlerin şu an ne kadar kalabalık olduğunu görmesine yardım eder; böylece en sakin yeri seçip beklemeden geçersin. Bir öğrenci projesidir ve bildirimler senin gibi öğrencilerden gelir.",
    sections: [
      {
        heading: "Nasıl kullanılır",
        items: [
          "Yerler sayfasını aç ve kartın rengine bak: yeşil sakin, kırmızı kalabalık.",
          "Gördüğün seviyeye dokunarak bildir. Bildirmek için hesabın olmalı.",
          "En iyi yeri hemen bulmak için üstteki Şu an en az kalabalık kartını kullan.",
          "Bir yeri yıldızlayıp takip et: sakinleşince sayfa sana söyler.",
        ],
      },
      {
        heading: "Puanlar ve seviyeler",
        items: [
          "Her bildirim 10 puan kazandırır.",
          "Sakin bir yeri ilk bildiren sen olursan +5 (keşif bonusu).",
          "Günün ilk bildirimi için +5.",
          "Bir günde 3 farklı yeri bildirirsen +10 (günlük hedef).",
          "Seviyeler: Yeni 0'dan, Yardımcı 50'den, Düzenli 150'den, Sıra Kahramanı 400'den, Efsane 1000 puandan başlar.",
          "Her yeri 5 dakikada bir, saatte en çok 12 kez bildirebilirsin.",
        ],
      },
      {
        heading: "Rozetler",
        items: [
          "İlk bildirim, Keşifçi, Erkenci, Öğle kalabalığı, Kâşif, 3 günlük seri, 7 günlük seri ve 50 bildirim. Profilin her rozetin nasıl kazanıldığını gösterir.",
        ],
      },
      {
        heading: "Gizlilik",
        items: [
          "Takma ad ve şifreyle kayıt olursun. E-posta ya da gerçek adını asla istemeyiz.",
          "Bir bildirim yalnızca yeri, seviyeyi ve zamanı (ve bir ağırlığı) saklar. Kimin gönderdiğini tutan bir alanı yoktur.",
          "Puanların, serin ve rozetlerin bildirimlerden ayrı saklanır; yer ve zaman bulunur ama seviye asla. Sunucuyu işleten kişi veritabanının tamamına sahiptir ve ikisini zamandan eşleştirebilir: bu bir öğrenci projesidir, kasa değil.",
          "Takma adın sıralamada görünür. Gerçek adını kullanma.",
          "Dilin, takip ettiğin yerler ve oturumun tarayıcında kalır.",
        ],
      },
      {
        heading: "Bilgiler nereden geliyor",
        items: [
          "Yerler ve notları üniversitenin kendi sayfalarından gelir.",
          "Servis saatleri üniversitenin servis sitesinden canlı okunur.",
          "Bir yerin ne kadar kalabalık olduğu yalnızca son 30 dakikanın bildirimlerinden gelir. Bildirimler yanlış olabilir.",
        ],
      },
    ],
  },
};

export const STRINGS: Record<Lang, Strings> = { en, tr };
