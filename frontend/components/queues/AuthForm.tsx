"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { RecoveryCode } from "./RecoveryCode";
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
  const [code, setCode] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setProblem(null);
    const words = {
      wrong: t.errorWrong, locked: t.errorLocked, taken: t.errorTaken, invalid: t.errorInvalid, error: t.errorGeneric,
    };
    if (mode === "signup") {
      const made = await signUp(nickname, password);
      setBusy(false);
      if (made.kind === "ok") {
        setMe({ kind: "in", profile: made.profile });
        setCode(made.recoveryCode); // shown once; the person goes on when they choose
      } else {
        setProblem(words[made.kind]);
      }
      return;
    }
    const outcome = await signIn(nickname, password);
    setBusy(false);
    if (outcome.kind === "ok") {
      setMe({ kind: "in", profile: outcome.profile });
      router.push("/queues");
    } else {
      setProblem(words[outcome.kind]);
    }
  }

  if (code !== null) return <RecoveryCode code={code} onContinue={() => router.push("/queues")} />;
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
      {mode === "login" && (
        <p className={styles.meta}>
          <Link href="/queues/recover">{t.forgotPassword}</Link>
        </p>
      )}
      <p className={styles.meta}>
        {mode === "login" ? <Link href="/queues/signup">{t.noAccount}</Link> : <Link href="/queues/login">{t.haveAccount}</Link>}
      </p>
    </form>
  );
}
