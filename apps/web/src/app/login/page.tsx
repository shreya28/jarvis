"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AuthForm } from "@/components/auth-form";
import { AuthShell } from "@/components/auth-shell";
import { auth } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

export default function LoginPage() {
  const router = useRouter();
  const { status, signIn } = useAuth();

  useEffect(() => {
    if (status === "signed-in") router.replace("/");
    if (status === "signed-out") {
      auth
        .status()
        .then((s) => s.setup_required && router.replace("/setup"))
        .catch(() => undefined); // the form will surface connectivity errors on submit
    }
  }, [status, router]);

  return (
    <AuthShell title="Welcome back" subtitle="Sign in to your JARVIS core.">
      <AuthForm mode="login" onSubmit={({ email, password }) => signIn(email, password)} />
    </AuthShell>
  );
}
