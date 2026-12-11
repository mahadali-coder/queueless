"use client";

import { useEffect, useState } from "react";
import { HealthStatus } from "../components/HealthStatus";
import { fetchHealth, type HealthView } from "../lib/health";

export default function Home() {
  const [view, setView] = useState<HealthView>({ kind: "loading" });

  useEffect(() => {
    let current = true;
    fetchHealth().then((result) => {
      if (current) setView(result);
    });
    return () => {
      current = false;
    };
  }, []);

  return (
    <main>
      <h1>Frontend</h1>
      <HealthStatus view={view} />
    </main>
  );
}
