import { useRef, useState } from "react";
import { useQueues } from "./Shell";
import { submitReport } from "./submitReport";
import type { ReportResult } from "./types";

export type ReportNotes = {
  failed: boolean;
  prompt: boolean; // the visitor must sign in first
  wait: number | null; // seconds to wait before this place can be reported again
  earned: string | null; // "+20 points: report, scout bonus"
};

// One report at a time: the checks, the call, and what to say about the answer. `onDone` gets the
// answer so the page can show the new status of the place.
export function useReport(onDone: (result: ReportResult) => void) {
  const { t, me, setMe } = useQueues();
  const pending = useRef<number | null>(null); // answers a second tap at once, before a render
  const [pendingId, setPendingId] = useState<number | null>(null);
  const [notes, setNotes] = useState<ReportNotes>({ failed: false, prompt: false, wait: null, earned: null });

  async function report(id: number, level: number, waitMinutes: number | null = null) {
    if (me.kind === "loading" || me.kind === "unknown") return;
    if (me.kind === "out") {
      setNotes({ failed: false, prompt: true, wait: null, earned: null });
      return;
    }
    if (pending.current !== null) return;
    pending.current = id;
    setPendingId(id);
    setNotes({ failed: false, prompt: false, wait: null, earned: null });
    const outcome = await submitReport(id, level, undefined, undefined, waitMinutes);
    pending.current = null;
    setPendingId(null);
    if (outcome.kind === "signin") {
      setMe({ kind: "out" });
      setNotes({ failed: false, prompt: true, wait: null, earned: null });
    } else if (outcome.kind === "wait") {
      setNotes({ failed: false, prompt: false, wait: outcome.seconds, earned: null });
    } else if (outcome.kind === "error") {
      setNotes({ failed: true, prompt: false, wait: null, earned: null });
    } else {
      const done = outcome.result;
      setMe({ kind: "in", profile: done.profile });
      setNotes({ failed: false, prompt: false, wait: null, earned: t.earnedLine(done.earned.points, done.earned.reasons) });
      onDone(done);
    }
  }

  return { pendingId, report, notes };
}
