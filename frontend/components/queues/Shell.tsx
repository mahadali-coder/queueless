"use client";

import Image from "next/image";
import Link from "next/link";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { fetchMe } from "./fetchMe";
import styles from "./shell.module.css";
import { KEYS, parseLang } from "./storage";
import { STRINGS, type Lang, type Strings } from "./strings";
import type { Profile } from "./types";
import { useStored } from "./useStored";

export type NavId = "places" | "insights" | "leaderboard" | "profile" | "login" | "signup" | "about" | "recover";
// "unknown": the check could not be made (the network), which is not the same as signed out.
export type Me = { kind: "loading" } | { kind: "unknown" } | { kind: "out" } | { kind: "in"; profile: Profile };

type Queues = { lang: Lang; t: Strings; toggleLang: () => void; me: Me; setMe: (me: Me) => void };
const QueuesContext = createContext<Queues | null>(null);

// The language, the texts and who is signed in, for the pages inside a Shell.
export function useQueues(): Queues {
  const found = useContext(QueuesContext);
  if (found === null) throw new Error("useQueues needs a Shell around the page");
  return found;
}

const UNIVERSITY = "https://www.ozyegin.edu.tr";
const LIBRARY = "https://library.ozyegin.edu.tr/en/opening-hours";
const SHUTTLE = "https://shuttle.ozyegin.edu.tr/?lang=en";
const outside = { target: "_blank", rel: "noopener noreferrer" } as const;
const RETRY_MS = 15000;

// Whether the device itself is set to dark (the page follows it until the person chooses).
function watchScheme(onChange: () => void) {
  if (typeof window.matchMedia !== "function") return () => {};
  const query = window.matchMedia("(prefers-color-scheme: dark)");
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
const systemIsDark = () =>
  typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;

// The header (logo, name, menu, who is signed in, language), the page, and the footer.
export function Shell({ active, children }: { active: NavId; children: ReactNode }) {
  const [langRaw, changeLang] = useStored(KEYS.lang);
  const lang = parseLang(langRaw);
  const t = STRINGS[lang];
  const [me, setMe] = useState<Me>({ kind: "loading" });
  const [themeRaw, changeTheme] = useStored(KEYS.theme);
  const systemDark = useSyncExternalStore(watchScheme, systemIsDark, () => false);
  const dark = themeRaw === "dark" || (themeRaw !== "light" && systemDark);

  useEffect(() => {
    const page = document.documentElement;
    if (themeRaw === "dark" || themeRaw === "light") page.dataset.theme = themeRaw;
    else delete page.dataset.theme; // follow the device
  }, [themeRaw]);

  const check = useCallback(() => {
    void fetchMe().then((view) => {
      if (view.kind === "in") setMe({ kind: "in", profile: view.profile });
      else setMe(view.kind === "out" ? { kind: "out" } : { kind: "unknown" });
    });
  }, []);

  useEffect(() => {
    check();
  }, [check]);

  useEffect(() => {
    if (me.kind !== "unknown") return;
    const timer = setTimeout(check, RETRY_MS); // ask again until it is known
    return () => clearTimeout(timer);
  }, [me.kind, check]);

  const value = useMemo(
    () => ({ lang, t, toggleLang: () => changeLang(() => (lang === "en" ? "tr" : "en")), me, setMe }),
    [lang, t, changeLang, me],
  );
  const mark = (id: NavId) => (active === id ? ("page" as const) : undefined);
  const brand = <Link href="/queues">QueueLess</Link>;
  return (
    <QueuesContext.Provider value={value}>
      <a className={styles.skip} href="#content">
        {t.skip}
      </a>
      <header className={styles.shellHeader}>
        <div className={styles.brandRow}>
          <a className={styles.logo} href={UNIVERSITY} {...outside}>
            <Image src="/ozu-logo.png" alt="Özyeğin University" width={95} height={28} unoptimized priority />
          </a>
          {active === "places" ? <h1 className={styles.brand}>{brand}</h1> : <p className={styles.brand}>{brand}</p>}
          <button
            type="button"
            className={styles.themeButton}
            aria-label={t.themeLabel}
            aria-pressed={dark}
            onClick={() => changeTheme(() => (dark ? "light" : "dark"))}
          >
            {dark ? "☀️" : "🌙"}
          </button>
          <button type="button" className={styles.lang} onClick={value.toggleLang}>
            {t.language}
          </button>
        </div>
        <nav aria-label="Main" className={styles.nav}>
          <Link href="/queues" aria-current={mark("places")}>{t.navPlaces}</Link>
          <Link href="/queues/insights" aria-current={mark("insights")}>{t.navInsights}</Link>
          <Link href="/queues/leaderboard" aria-current={mark("leaderboard")}>{t.navLeaderboard}</Link>
          {me.kind === "in" && (
            <Link href="/queues/profile" className={styles.chip} aria-current={mark("profile")}>
              {`${me.profile.username} · ${t.levelNames[me.profile.level]} · ${t.pointsLabel(me.profile.points)} · 🔥 ${me.profile.streak}`}
            </Link>
          )}
          {me.kind === "out" && (
            <>
              <Link href="/queues/login" aria-current={mark("login")}>{t.signIn}</Link>
              <Link href="/queues/signup" className={styles.signup} aria-current={mark("signup")}>{t.signUp}</Link>
            </>
          )}
        </nav>
      </header>
      <main id="content" className={styles.page}>{children}</main>
      <footer className={styles.footer}>
        <p>{t.footerNote}</p>
        <nav aria-label="Footer" className={styles.footerLinks}>
          <a href={UNIVERSITY} {...outside}>{t.footerUniversity}</a>
          <a href={LIBRARY} {...outside}>{t.footerLibrary}</a>
          <a href={SHUTTLE} {...outside}>{t.footerShuttle}</a>
          <Link href="/queues/about">{t.footerAbout}</Link>
          <Link href="/status">{t.footerStatus}</Link>
        </nav>
      </footer>
    </QueuesContext.Provider>
  );
}
