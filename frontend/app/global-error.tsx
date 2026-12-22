"use client";

import { useEffect } from "react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Global app error:", error);
  }, [error]);

  return (
    <html lang="en" className="dark">
      <body className="min-h-screen flex items-center justify-center bg-[#050B18] text-[#F1F5F9] px-6 font-sans antialiased">
        <div className="max-w-md w-full rounded-2xl border border-white/10 bg-[#0D1526] p-8 text-center shadow-2xl space-y-5">
          <h1 className="text-2xl font-bold text-white">Application Error</h1>
          <p className="text-sm text-[#94A3B8] leading-relaxed">
            LYSTRA encountered a critical error. Please reload the application or try again.
          </p>
          {error.digest && (
            <p className="text-xs font-mono text-[#64748B]">Ref: {error.digest}</p>
          )}
          <button
            type="button"
            onClick={reset}
            className="inline-flex items-center justify-center px-5 py-2.5 rounded-lg bg-[#7C3AED] hover:bg-[#9F67FF] text-white text-sm font-medium transition-colors"
          >
            Reload App
          </button>
        </div>
      </body>
    </html>
  );
}
