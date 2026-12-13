"use client";

import { useState } from "react";
import styles from "./account.module.css";
import { useQueues } from "./Shell";

// The recovery code, shown once. Going on is the person's choice, after seeing it.
export function RecoveryCode({ code, onContinue }: { code: string; onContinue: () => void }) {
  const { t } = useQueues();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
    } catch {
      // the device does not allow it: the code is on the screen to be written down
    }
  }

  return (
    <section className={styles.form} aria-label={t.recoveryTitle}>
      <h1>{t.recoveryTitle}</h1>
      <p className={styles.meta}>{t.recoveryKeep}</p>
      <code className={styles.code} data-testid="recovery-code">
        {code}
      </code>
      <button type="button" className={styles.secondary} onClick={() => void copy()}>
        {copied ? t.codeCopied : t.copyCode}
      </button>
      <button type="button" className={styles.primary} onClick={onContinue}>
        {t.continueLabel}
      </button>
    </section>
  );
}
