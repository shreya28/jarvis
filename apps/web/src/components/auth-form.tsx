"use client";

import { useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api";
import { Alert, Button, TextField } from "@/components/ui";

type Mode = "login" | "setup";

type Props = {
  mode: Mode;
  onSubmit: (values: { email: string; password: string; displayName: string }) => Promise<void>;
};

const MIN_PASSWORD = 12;

export function AuthForm({ mode, onSubmit }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<{ message: string; requestId?: string | null } | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    const local: Record<string, string> = {};
    if (mode === "setup" && !displayName.trim()) local.display_name = "Tell JARVIS what to call you.";
    if (mode === "setup" && password.length < MIN_PASSWORD)
      local.password = `Use at least ${MIN_PASSWORD} characters.`;
    setFieldErrors(local);
    if (Object.keys(local).length) return;

    setPending(true);
    try {
      await onSubmit({ email: email.trim(), password, displayName: displayName.trim() });
    } catch (err) {
      if (err instanceof ApiError) {
        const fields: Record<string, string> = {};
        for (const fe of err.problem.errors ?? []) fields[fe.field] = fe.message;
        setFieldErrors(fields);
        setError({ message: err.problem.detail, requestId: err.problem.request_id });
      } else {
        setError({ message: "Something went wrong. Please try again." });
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4" aria-label={mode === "login" ? "Sign in" : "Create owner account"}>
      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
      {mode === "setup" && (
        <TextField
          label="Your name"
          name="display_name"
          autoComplete="name"
          value={displayName}
          onChange={(e) => setDisplayName(e.target.value)}
          error={fieldErrors.display_name}
          maxLength={100}
          required
        />
      )}
      <TextField
        label="Email"
        name="email"
        type="email"
        autoComplete={mode === "login" ? "username" : "email"}
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        error={fieldErrors.email}
        required
      />
      <TextField
        label="Password"
        name="password"
        type="password"
        autoComplete={mode === "login" ? "current-password" : "new-password"}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        error={fieldErrors.password}
        hint={mode === "setup" ? `At least ${MIN_PASSWORD} characters. A passphrase works well.` : undefined}
        maxLength={128}
        required
      />
      <Button type="submit" loading={pending} className="mt-2 h-11">
        {mode === "login" ? "Sign in" : "Create owner account"}
      </Button>
    </form>
  );
}
