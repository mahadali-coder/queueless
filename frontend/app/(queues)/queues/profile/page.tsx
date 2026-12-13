"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { signOut } from "../../../../components/queues/authCalls";
import { fetchHistory, type HistoryView } from "../../../../components/queues/fetchHistory";
import styles from "../../../../components/queues/account.module.css";
import { Shell, useQueues } from "../../../../components/queues/Shell";
import { BADGE_ICONS } from "../../../../components/queues/types";
import { levelProgress, timeAgo } from "../../../../components/queues/words";

function ProfileView() {
  const { t, me, setMe } = useQueues();
  const [signOutFailed, setSignOutFailed] = useState(false);
  const [history, setHistory] = useState<HistoryView>({ kind: "loading" });
  const [now] = useState(() => new Date());
  const signedIn = me.kind === "in";

  useEffect(() => {
    if (!signedIn) return;
    let alive = true;
    void fetchHistory().then((found) => {
      if (alive) setHistory(found);
    });
    return () => {
      alive = false;
    };
  }, [signedIn]);
  if (me.kind === "loading" || me.kind === "unknown") return <p>{t.loadingPattern}</p>;
  if (me.kind === "out") {
    return (
      <section className={styles.form}>
        <p>{t.notSignedIn}</p>
        <Link href="/queues/login">{t.signIn}</Link>
      </section>
    );
  }
  const profile = me.profile;
  async function leave() {
    const done = await signOut();
    if (done.kind === "ok") setMe({ kind: "out" });
    else setSignOutFailed(true); // the session is still open: do not say otherwise
  }
  const next = profile.next_level !== null && profile.points_to_next !== null
    ? t.nextLevel(profile.points_to_next, t.levelNames[profile.next_level])
    : t.topLevel;
  return (
    <section className={styles.profile}>
      <h1>{profile.username}</h1>
      <p className={styles.levelName}>{t.levelNames[profile.level]}</p>
      <div
        role="progressbar"
        aria-label={t.levelNames[profile.level]}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={levelProgress(profile)}
        className={styles.progress}
      >
        <span style={{ width: `${levelProgress(profile)}%` }} />
      </div>
      <p className={styles.meta}>{next}</p>
      <p className={styles.meta}>{t.dailyGoal(profile.today_places, profile.daily_goal)}</p>
      <div
        role="progressbar"
        aria-label={t.dailyGoal(profile.today_places, profile.daily_goal)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.min(100, Math.round((profile.today_places / profile.daily_goal) * 100))}
        className={styles.progress}
      >
        <span style={{ width: `${Math.min(100, (profile.today_places / profile.daily_goal) * 100)}%` }} />
      </div>
      <ul className={styles.stats}>
        <li>{t.pointsLabel(profile.points)}</li>
        <li>{t.streakLabel(profile.streak)}</li>
        <li>{t.reportsSent(profile.reports)}</li>
      </ul>
      <h2>{t.recentReports}</h2>
      {history.kind === "ok" && history.items.length === 0 && <p className={styles.meta}>{t.noHistory}</p>}
      {history.kind === "ok" && history.items.length > 0 && (
        <ul className={styles.history}>
          {history.items.map((item) => (
            <li key={`${item.location_id}-${item.created_at}`} data-testid="history">
              <span>{item.name}</span>
              <span>{`+${item.points}`}</span>
              <span>{timeAgo(item.created_at, now, t)}</span>
            </li>
          ))}
        </ul>
      )}
      <h2>{t.badgesTitle}</h2>
      <ul className={styles.badges}>
        {profile.badges.map((badge) => (
          <li key={badge.id} data-testid="badge" data-earned={String(badge.earned)}>
            <span aria-hidden="true" className={styles.badgeIcon}>{badge.earned ? BADGE_ICONS[badge.id] : "🔒"}</span>
            <span>
              <strong>{t.badges[badge.id].name}</strong>
              <small>{t.badges[badge.id].how}</small>
            </span>
          </li>
        ))}
      </ul>
      {signOutFailed && <p role="alert">{t.signOutFailed}</p>}
      <button type="button" className={styles.secondary} onClick={() => void leave()}>
        {t.signOut}
      </button>
    </section>
  );
}

export default function ProfilePage() {
  return (
    <Shell active="profile">
      <ProfileView />
    </Shell>
  );
}
