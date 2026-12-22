"use client";

import { useEffect } from "react";
import Link from "next/link";
import { AlertTriangle, RefreshCcw, Home } from "lucide-react";

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("App route error:", error);
  }, [error]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-background text-text-primary px-6">
      <div className="glass-card max-w-md w-full p-8 text-center space-y-5">
        <div className="mx-auto w-12 h-12 rounded-2xl bg-red-500/15 border border-red-500/30 flex items-center justify-center text-red-400">
          <AlertTriangle className="w-6 h-6" aria-hidden="true" />
        </div>
        <div className="space-y-2">
          <h1 className="text-xl font-bold text-white">Something went wrong</h1>
          <p className="text-sm text-text-secondary leading-relaxed">
            An unexpected error occurred while rendering this view. You can try again or return to chat.
          </p>
          {error.digest && (
            <p className="text-xs font-mono text-text-muted pt-1">Ref: {error.digest}</p>
          )}
        </div>
        <div className="flex items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={reset}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-primary hover:bg-primary-light text-white text-sm font-medium transition-colors"
          >
            <RefreshCcw className="w-4 h-4" aria-hidden="true" />
            Try Again
          </button>
          <Link
            href="/chat"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-text-primary text-sm font-medium transition-colors"
          >
            <Home className="w-4 h-4" aria-hidden="true" />
            Go to Chat
          </Link>
        </div>
      </div>
    </div>
  );
}
