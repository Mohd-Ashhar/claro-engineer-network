import type { Metadata } from "next";
import { Suspense } from "react";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="grid flex-1 place-items-center px-4 py-12">
      <div className="w-full max-w-sm space-y-6">
        <header className="space-y-1">
          <p className="text-sm font-semibold text-primary">Claro Energy</p>
          <h1 className="text-2xl font-semibold tracking-tight">Engineer Network</h1>
          <p className="text-sm text-muted-foreground">Sign in with your Claro operations account.</p>
        </header>
        <Suspense>
          <LoginForm />
        </Suspense>
        <p className="text-xs text-muted-foreground">Accounts are created by an administrator.</p>
      </div>
    </main>
  );
}
