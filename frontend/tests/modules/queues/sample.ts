import type { LocationStatus } from "../../../components/queues/types";

// One location as the backend answers it; a test changes only what it is about.
export function sample(change: Partial<LocationStatus> = {}): LocationStatus {
  return {
    id: 1,
    name: "Main dining hall",
    category: "dining",
    kind: "queue",
    building: "Main building",
    note: "Usually very busy Mon–Fri 12:00–13:00 (long lines)",
    info_url: null,
    level: null,
    trend: null,
    confidence: "none",
    wait_minutes: null,
    report_count: 0,
    last_report_at: null,
    ...change,
  };
}
