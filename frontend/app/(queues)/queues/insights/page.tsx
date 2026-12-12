"use client";

import { useEffect, useState } from "react";
import { PatternChart } from "../../../../components/queues/PatternChart";
import { fetchInsights, type InsightsView } from "../../../../components/queues/fetchInsights";
import styles from "../../../../components/queues/account.module.css";
import { Shell, useQueues } from "../../../../components/queues/Shell";
import { istanbulHour } from "../../../../components/queues/words";

function Insights() {
  const { t } = useQueues();
  const [view, setView] = useState<InsightsView>({ kind: "loading" });
  const [hour] = useState(() => istanbulHour(new Date()));

  useEffect(() => {
    let alive = true;
    void fetchInsights().then((found) => {
      if (alive) setView(found);
    });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <section>
      <h1>{t.insightsTitle}</h1>
      <p className={styles.meta}>{t.insightsIntro}</p>
      {view.kind === "loading" && <p>{t.loadingPattern}</p>}
      {view.kind === "error" && <p role="alert">{t.unreachable}</p>}
      {view.kind === "ok" &&
        view.items.map((item) => (
          <section key={item.category} aria-label={t.categories[item.category]} className={styles.insight}>
            <h2>{t.categories[item.category]}</h2>
            <PatternChart pattern={{ location_id: 0, now_hour: hour, hours: item.hours }} t={t} summary={false} />
            {item.busiest_hour === null && item.quietest_hour === null && <p className={styles.meta}>{t.notEnoughReports}</p>}
            {item.busiest_hour !== null && <p className={styles.meta}>{t.busiestAround(item.busiest_hour)}</p>}
            {item.quietest_hour !== null && <p className={styles.meta}>{t.quietestAround(item.quietest_hour)}</p>}
            {item.quietest_hour !== null && <p className={styles.advice}>{t.bestTimeToGo(item.quietest_hour)}</p>}
          </section>
        ))}
    </section>
  );
}

export default function InsightsPage() {
  return (
    <Shell active="insights">
      <Insights />
    </Shell>
  );
}
