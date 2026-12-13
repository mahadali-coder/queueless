import { redirect } from "next/navigation";

// The app lives at /queues; the backend's status is at /status.
export default function Home() {
  redirect("/queues");
}
