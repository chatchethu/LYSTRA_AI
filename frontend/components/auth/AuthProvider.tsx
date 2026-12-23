"use client";

import React, { createContext, useContext, useState, useEffect, useCallback } from "react";
import { useRouter } from "next/navigation";
import { getApiUrl, tryRefreshToken, isPublicAuthPath } from "@/lib/api/client";
import { useChatStore } from "@/store/chatStore";

const API_BASE = getApiUrl();

interface User {
  id: string;
  email: string;
  username: string;
  display_name?: string | null;
  timezone?: string | null;
  default_location?: string | null;
}

interface AuthContextType {
  user: User | null;
  isAuthLoaded: boolean;
  isAuthenticated: boolean;
  login: (user: User) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [isLoaded, setIsLoaded] = useState(false);

  // On mount: check if we already have a valid session cookie
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        let res = await fetch(`${API_BASE}/api/v1/auth/me`, {
          credentials: "include",
        });

        // Attempt a silent cookie refresh once when the session check returns 401
        // on non-public routes (avoid unnecessary refresh calls on login/register pages).
        if (res.status === 401 && !isPublicAuthPath()) {
          const refreshed = await tryRefreshToken();
          if (refreshed && active) {
            res = await fetch(`${API_BASE}/api/v1/auth/me`, {
              credentials: "include",
            });
          }
        }

        if (active && res.ok) {
          const data = await res.json();
          setUser({
            id: data.id,
            email: data.email,
            username: data.username,
            display_name: data.display_name ?? null,
            timezone: data.timezone ?? null,
          });
        }
      } catch {
        // No session — that's fine, user is logged out
      } finally {
        if (active) setIsLoaded(true);
      }
    })();

    return () => {
      active = false;
    };
  }, []);

  /** Called after a successful login or profile update — syncs global context immediately */
  const login = useCallback((userData: User) => {
    setUser((prev) => ({ ...(prev || {}), ...userData }));
    try {
      if (userData.default_location !== undefined) {
        if (userData.default_location) {
          localStorage.setItem("lystra_user_location", userData.default_location);
        } else {
          localStorage.removeItem("lystra_user_location");
        }
      }
    } catch {}
  }, []);

  /** Calls the backend logout endpoint to clear HttpOnly cookies */
  const logout = useCallback(async () => {
    try {
      await fetch(`${API_BASE}/api/v1/auth/logout`, {
        method: "POST",
        credentials: "include",
      });
    } catch {}
    useChatStore.getState().clearChat();
    setUser(null);
    router.push("/login");
  }, [router]);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthLoaded: isLoaded,
        isAuthenticated: !!user && isLoaded,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
