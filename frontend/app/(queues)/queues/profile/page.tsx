"use client";

import Link from "next/link";
import { useState } from "react";
import { signOut } from "../../../../components/queues/authCalls";
import styles from "../../../../components/queues/account.module.css";
import { Shell, useQueues } from "../../../../components/queues/Shell";
import { BADGE_ICONS } from "../../../../components/queues/types";
import { levelProgress } from "../../../../components/queues/words";

function ProfileView() {
  const { t, me, setMe } = useQueues();
  const [signOutFailed, setSignOutFailed] = useState(false);
  if (me.kind === "loading") return <p>{t.loadingPattern}</p>;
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
      <ul className={styles.stats}>
        <li>{t.pointsLabel(profile.points)}</li>
        <li>{t.streakLabel(profile.streak)}</li>
        <li>{t.reportsSent(profile.reports)}</li>
      </ul>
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
