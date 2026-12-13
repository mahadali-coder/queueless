import Link from "next/link";
import styles from "./queues.module.css";
import type { Me } from "./Shell";
import type { Strings } from "./strings";
import type { ReportNotes } from "./useReport";

// What to say about a report: the points, a sign in prompt, a wait, a failure.
export function ReportMessages({ notes, me, t }: { notes: ReportNotes; me: Me; t: Strings }) {
  return (
    <>
      {notes.earned !== null && (
        <p role="status" className={styles.toast}>
          {notes.earned}
        </p>
      )}
      {notes.prompt && me.kind !== "in" && (
        <p role="status" className={styles.prompt}>
          <span>{t.signInToReport}</span> <Link href="/queues/login">{t.signIn}</Link>{" "}
          <Link href="/queues/signup">{t.signUp}</Link>
        </p>
      )}
      {notes.failed && <p role="alert">{t.reportFailed}</p>}
      {notes.wait !== null && <p role="alert">{t.waitToReport(notes.wait)}</p>}
    </>
  );
}
