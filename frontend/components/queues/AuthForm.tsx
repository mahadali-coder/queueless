"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { signIn, signUp } from "./authCalls";
import styles from "./account.module.css";
import { useQueues } from "./Shell";

// The sign in and the sign up form: a nickname and a password, and nothing else.
export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const { t, setMe } = useQueues();
  const router = useRouter();
  const [nickname, setNickname] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setProblem(null);
    const outcome = mode === "login" ? await signIn(nickname, password) : await signUp(nickname, password);
    setBusy(false);
    if (outcome.kind === "ok") {
      setMe({ kind: "in", profile: outcome.profile });
      router.push("/queues");
      return;
    }
    const words = {
      wrong: t.errorWrong, locked: t.errorLocked, taken: t.errorTaken, invalid: t.errorInvalid, error: t.errorGeneric,
    };
    setProblem(words[outcome.kind]);
  }

  return (
    <form className={styles.form} onSubmit={(event) => void submit(event)}>
      <h1>{mode === "login" ? t.signInTitle : t.signUpTitle}</h1>
      {mode === "signup" && <p id="auth-rules" className={styles.meta}>{t.signUpRules}</p>}
      <label>
        {t.nickname}
        <input value={nickname} onChange={(event) => setNickname(event.target.value)} maxLength={20} aria-describedby={mode === "signup" ? "auth-rules" : undefined} autoComplete="username" autoCapitalize="none" spellCheck={false} />
      </label>
      <label>
        {t.password}
        <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} maxLength={72} aria-describedby={mode === "signup" ? "auth-rules" : undefined} autoComplete={mode === "login" ? "current-password" : "new-password"} />
      </label>
      {problem !== null && <p role="alert">{problem}</p>}
      <button type="submit" disabled={busy} className={styles.primary}>
        {mode === "login" ? t.signIn : t.createAccount}
      </button>
      <p className={styles.meta}>
        {mode === "login" ? <Link href="/queues/signup">{t.noAccount}</Link> : <Link href="/queues/login">{t.haveAccount}</Link>}
      </p>
    </form>
  );
}
