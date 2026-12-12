import { AuthForm } from "../../../../components/queues/AuthForm";
import { Shell } from "../../../../components/queues/Shell";

export default function SignupPage() {
  return (
    <Shell active="signup">
      <AuthForm mode="signup" />
    </Shell>
  );
}
