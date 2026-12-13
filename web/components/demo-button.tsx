"use client";

import { ArrowRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { errorMessage, requestApi, saveAccess, type Invite } from "@/lib/api";
import { Notice } from "./shell";

export function DemoButton() {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function start() {
    setPending(true);
    setError("");
    try {
      const invite = await requestApi<Invite>("/demo", { method: "POST" });
      saveAccess("candidate", invite.id, invite.candidate_token);
      if (invite.review_token) saveAccess("review", invite.id, invite.review_token);
      router.push(`/interview/${invite.id}`);
    } catch (error) {
      setError(errorMessage(error, "The demo is temporarily unavailable. Try again."));
      setPending(false);
    }
  }

  return (
    <div className="action-stack">
      <button className="button button-primary" disabled={pending} onClick={start}>
        {pending ? "Opening interview…" : "Try a live interview"}<ArrowRight size={17} aria-hidden />
      </button>
      {error && <Notice warning>{error}</Notice>}
    </div>
  );
}
