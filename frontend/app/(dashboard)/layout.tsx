"use client";

import { AppShell } from "@/components/layout/AppShell";
import { useEffect } from "react";
import { useChatStore } from "@/store/chatStore";

declare global {
  interface Window {
    __setGlobalConversationId?: (id: string | null) => void;
  }
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const setConversationId = useChatStore((state) => state.setConversationId);

  // Expose global nav functions for backwards compat temporarily
  useEffect(() => {
    window.__setGlobalConversationId = setConversationId;
  }, [setConversationId]);

  return (
    <AppShell>
      {children}
    </AppShell>
  );
}
