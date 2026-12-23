"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthForm } from "@/components/auth-form";
import { AuthShell } from "@/components/auth-shell";
import { auth } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

export default function SetupPage() {
  const router = useRouter();
  const { status, setUp } = useAuth();
  const [closed, setClosed] = useState(false);

  useEffect(() => {
    if (status === "signed-in") router.replace("/");
    if (status === "signed-out") {
      auth
        .status()
        .then((s) => setClosed(!s.registration_open))
        .catch(() => undefined);
    }
  }, [status, router]);

  if (closed) {
    return (
      <AuthShell title="Already set up" subtitle="This JARVIS core already has an owner.">
        <Link href="/login" className="text-sm font-medium text-accent underline-offset-4 hover:underline">
          Go to sign in
        </Link>
      </AuthShell>
    );
  }

  return (
    <AuthShell
      title="Set up JARVIS"
      subtitle="Create the owner account. It stays on this machine; nothing is sent anywhere else."
    >
      <AuthForm
        mode="setup"
        onSubmit={({ email, password, displayName }) => setUp(email, displayName, password)}
      />
    </AuthShell>
  );
}
