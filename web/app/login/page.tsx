import { AuthForm } from "@/components/AuthForm";

export default function LoginPage() {
  return (
    <main className="container narrow">
      <AuthForm kind="login" />
    </main>
  );
}
