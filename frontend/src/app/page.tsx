"use client";

import { ToastProvider } from "@/components/Toast";
import { LoginGate } from "@/components/LoginGate";

/**
 * Zero-trust shell: nothing but the toast provider and the login gate is
 * rendered here. The dashboard is dynamically imported by LoginGate only
 * after the server vouches for the session — before that, there is no
 * runtime connection between the login screen and the panel.
 */
export default function Page() {
  return (
    <ToastProvider>
      <LoginGate />
    </ToastProvider>
  );
}
