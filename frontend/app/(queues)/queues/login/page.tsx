import { AuthForm } from "../../../../components/queues/AuthForm";
import { Shell } from "../../../../components/queues/Shell";

export default function LoginPage() {
  return (
    <Shell active="login">
      <AuthForm mode="login" />
    </Shell>
  );
}
