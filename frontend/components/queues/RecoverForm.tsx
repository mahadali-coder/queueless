"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { recover } from "./authCalls";
import styles from "./account.module.css";
import { RecoveryCode } from "./RecoveryCode";
import { useQueues } from "./Shell";

// A lost password: the nickname, the recovery code and a new password.
export function RecoverForm() {
  const { t, setMe } = useQueues();
  const router = useRouter();
  const [nickname, setNickname] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [fresh, setFresh] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setProblem(null);
    const outcome = await recover(nickname, code, password);
    setBusy(false);
    if (outcome.kind === "ok") {
      setMe({ kind: "in", profile: outcome.profile });
      setFresh(outcome.recoveryCode);
      return;
    }
    const words = {
      wrong: t.errorRecoverWrong, locked: t.errorLocked, invalid: t.errorRecoverInvalid, error: t.errorGeneric,
    };
    setProblem(words[outcome.kind]);
  }

  if (fresh !== null) return <RecoveryCode code={fresh} onContinue={() => router.push("/queues")} />;
  return (
    <form className={styles.form} onSubmit={(event) => void submit(event)}>
      <h1>{t.recoverTitle}</h1>
      <label>
        {t.nickname}
        <input value={nickname} onChange={(event) => setNickname(event.target.value)} maxLength={64} autoComplete="username" autoCapitalize="none" spellCheck={false} />
      </label>
      <label>
        {t.recoveryCodeLabel}
        <input value={code} onChange={(event) => setCode(event.target.value)} maxLength={64} autoComplete="off" autoCapitalize="none" spellCheck={false} />
      </label>
      <label>
        {t.newPassword}
        <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} maxLength={72} autoComplete="new-password" />
      </label>
      {problem !== null && <p role="alert">{problem}</p>}
      <button type="submit" disabled={busy} className={styles.primary}>
        {t.recoverButton}
      </button>
    </form>
  );
}
