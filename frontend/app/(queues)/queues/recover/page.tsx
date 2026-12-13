import { RecoverForm } from "../../../../components/queues/RecoverForm";
import { Shell } from "../../../../components/queues/Shell";

export default function RecoverPage() {
  return (
    <Shell active="recover">
      <RecoverForm />
    </Shell>
  );
}
