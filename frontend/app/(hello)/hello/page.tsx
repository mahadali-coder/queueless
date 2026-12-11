"use client";

import { useEffect, useState } from "react";
import { Greeting } from "../../../components/hello/Greeting";
import { fetchGreeting, type GreetingView } from "../../../components/hello/fetchGreeting";

export default function HelloPage() {
  const [view, setView] = useState<GreetingView>({ kind: "loading" });

  useEffect(() => {
    let current = true;
    fetchGreeting().then((result) => {
      if (current) setView(result);
    });
    return () => {
      current = false;
    };
  }, []);

  return (
    <main>
      <h1>Hello</h1>
      <Greeting view={view} />
    </main>
  );
}
