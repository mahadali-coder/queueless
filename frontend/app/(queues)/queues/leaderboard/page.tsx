"use client";

import { useEffect, useState } from "react";
import { fetchLeaderboard, type LeaderboardView } from "../../../../components/queues/fetchLeaderboard";
import styles from "../../../../components/queues/account.module.css";
import { Shell, useQueues } from "../../../../components/queues/Shell";

function Board() {
  const { t, me } = useQueues();
  const [period, setPeriod] = useState<"week" | "all">("week");
  const [view, setView] = useState<LeaderboardView>({ kind: "loading" });

  useEffect(() => {
    let alive = true;
    void fetchLeaderboard(period).then((found) => {
      if (alive) setView(found);
    });
    return () => {
      alive = false;
    };
  }, [period]);

  function choose(next: "week" | "all") {
    if (next === period) return;
    setView({ kind: "loading" });
    setPeriod(next);
  }

  const mine = me.kind === "in" ? me.profile.username : null;
  return (
    <section>
      <h1>{t.leaderboardTitle}</h1>
      <div role="group" aria-label={t.leaderboardTitle} className={styles.filter}>
        <button type="button" aria-pressed={period === "week"} onClick={() => choose("week")}>{t.thisWeek}</button>
        <button type="button" aria-pressed={period === "all"} onClick={() => choose("all")}>{t.allTime}</button>
      </div>
      {view.kind === "loading" && <p>{t.loadingPattern}</p>}
      {view.kind === "error" && <p role="alert">{t.unreachable}</p>}
      {view.kind === "ok" && view.entries.length === 0 && <p>{t.noPointsYet}</p>}
      {view.kind === "ok" && view.entries.length > 0 && (
        <ol className={styles.board}>
          {view.entries.map((entry) => {
            const you = entry.username === mine;
            return (
              <li key={entry.username} data-testid="row" aria-current={you ? "true" : undefined} data-rank={entry.rank}>
                <span className={styles.rank}>{entry.rank}</span>
                <span className={styles.who}>{entry.username}</span>
                {you && <span className={styles.you}>{`(${t.you})`}</span>}
                <span className={styles.rowLevel}>{t.levelNames[entry.level]}</span>
                <span className={styles.rowPoints}>{entry.points}</span>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

export default function LeaderboardPage() {
  return (
    <Shell active="leaderboard">
      <Board />
    </Shell>
  );
}
