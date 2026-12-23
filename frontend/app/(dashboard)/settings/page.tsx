"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { User, Cpu, Database, Wrench, Palette, Key, Save, Trash2, ShieldCheck, Download } from "lucide-react";
import clsx from "clsx";
import { ApiClient, fetchApi } from "@/lib/api/client";
import { modelsClient } from "@/lib/api/models";
import { DEFAULT_USER_SETTINGS, UserSettingsData, settingsClient } from "@/lib/api/settings";
import { useAuth } from "@/components/auth/AuthProvider";
import { useChatStore } from "@/store/chatStore";
import { useToast } from "@/components/ui/ToastContext";

interface ModelOption {
  id?: string;
  name?: string;
}

interface ToolSummary {
  name: string;
  description?: string;
  risk_level?: string;
  permission_level?: string;
}

interface ToolPermissionItem {
  tool_name: string;
  level?: string;
  is_allowed?: boolean;
  requires_approval?: boolean;
}

interface UserProfile {
  id: string;
  email: string;
  username: string;
  display_name?: string | null;
  timezone?: string | null;
}

function getErrorMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState("ai");
  const [models, setModels] = useState<ModelOption[]>([]);
  const [isBusy, setIsBusy] = useState(false);
  const { showErrorToast, showToast } = useToast();
  const { user, logout, login } = useAuth();
  const clearChat = useChatStore((state) => state.clearChat);
  const [settings, setSettings] = useState<UserSettingsData>(DEFAULT_USER_SETTINGS);
  const [displayName, setDisplayName] = useState(user?.username || "");
  const [userTimezone, setUserTimezone] = useState("");
  const [userLocation, setUserLocation] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [toolsList, setToolsList] = useState<ToolSummary[]>([]);
  const [permissions, setPermissions] = useState<Record<string, ToolPermissionItem>>({});
  const [toolsLoaded, setToolsLoaded] = useState(false);
  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");
  const tempDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (activeTab !== "tools" || toolsLoaded) return;
    let active = true;
    Promise.all([
      ApiClient.get<ToolSummary[]>("/api/v1/tools").catch(() => []),
      ApiClient.get<{ permissions?: Record<string, string> }>("/api/v1/tools/permissions/me").catch(() => ({ permissions: {} })),
    ]).then(([tools, perms]) => {
      if (!active) return;
      setToolsList(Array.isArray(tools) ? tools : []);
      const map: Record<string, ToolPermissionItem> = {};
      for (const [toolName, level] of Object.entries(perms?.permissions || {})) {
        map[toolName] = { tool_name: toolName, level, is_allowed: true };
      }
      setPermissions(map);
      setToolsLoaded(true);
    });
    return () => {
      active = false;
    };
  }, [activeTab, toolsLoaded]);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsBusy(true);
    try {
      const payload: { display_name: string | null; timezone: string | null; password?: string } = {
        display_name: displayName.trim() || null,
        timezone: userTimezone.trim() || null,
      };
      if (newPassword) {
        if (newPassword.length < 8 || newPassword.length > 72) {
          showErrorToast("Password must be between 8 and 72 characters");
          setIsBusy(false);
          return;
        }
        payload.password = newPassword;
      }
      const updated = await fetchApi<UserProfile>("/api/v1/auth/me", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await settingsClient.update({ default_location: userLocation.trim() });
      try {
        if (userLocation.trim()) {
          localStorage.setItem("lystra_user_location", userLocation.trim());
        } else {
          localStorage.removeItem("lystra_user_location");
        }
      } catch {
        // ignore storage errors in restricted contexts
      }
      if (updated?.id) {
        login(updated);
        setDisplayName(updated.display_name || "");
        setUserTimezone(updated.timezone || "");
      }
      setNewPassword("");
      showToast("Profile updated", "success");
    } catch (err: unknown) {
      showErrorToast(getErrorMessage(err, "Failed to update profile"));
    } finally {
      setIsBusy(false);
    }
  };

  useEffect(() => {
    try {
      const savedDensity = localStorage.getItem("lystra_density");
      if (savedDensity === "compact" || savedDensity === "comfortable") setDensity(savedDensity);
    } catch {
      // Keep the accessible default when storage is unavailable.
    }
  }, []);

  useEffect(() => {
    setDisplayName(user?.display_name || "");
    setUserTimezone(user?.timezone || "");
  }, [user?.display_name, user?.timezone]);

  useEffect(() => {
    let active = true;
    ApiClient.get<UserProfile>("/api/v1/auth/me")
      .then((profile) => {
        if (!active) return;
        login(profile);
        setDisplayName(profile.display_name || "");
        setUserTimezone(profile.timezone || "");
      })
      .catch((error: unknown) => console.warn("Failed to load account profile:", error instanceof Error ? error.message : error));
    return () => { active = false; };
  }, [login]);

  useEffect(() => {
    try {
      document.documentElement.dataset.density = density;
    } catch {
      // ignore DOM access errors in restricted contexts
    }
  }, [density]);

  const handleDensityChange = (nextDensity: "comfortable" | "compact") => {
    setDensity(nextDensity);
    try {
      localStorage.setItem("lystra_density", nextDensity);
    } catch {
      // ignore storage errors in restricted contexts
    }
    showToast(`Display density set to ${nextDensity}`, "success");
  };

  useEffect(() => () => {
    if (tempDebounceRef.current) clearTimeout(tempDebounceRef.current);
  }, []);

  useEffect(() => {
    settingsClient
      .get()
      .then((res) => {
        if (res?.settings) {
          setSettings({ ...DEFAULT_USER_SETTINGS, ...res.settings });
          setUserLocation(res.settings.default_location || "");
        }
      })
      .catch((error: unknown) => console.warn(error instanceof Error ? error.message : error));

    modelsClient
      .list()
      .then((data: unknown) => {
        let extracted: unknown = Array.isArray(data)
          ? data
          : (data as { models?: unknown } | null)?.models ?? [];
        if (!Array.isArray(extracted)) extracted = [];
        setModels(extracted as ModelOption[]);
      })
      .catch((err: unknown) => {
        console.warn("Failed to load models:", err instanceof Error ? err.message : err);
        setModels([{ id: "qwen3:4b", name: "qwen3:4b" }]);
      });
  }, []);

  const updateSetting = async <K extends keyof UserSettingsData>(key: K, value: UserSettingsData[K]) => {
    const previous = settings[key];
    setSettings((prev) => ({ ...prev, [key]: value }));

    try {
      await settingsClient.update({ [key]: value });
      showToast("Setting saved", "success");
    } catch (error) {
      console.warn(error instanceof Error ? error.message : error);
      setSettings((prev) => ({ ...prev, [key]: previous }));
      showErrorToast("Failed to save setting");
    }
  };

  const handleTemperatureChange = (value: number) => {
    setSettings((prev) => ({ ...prev, temperature: value }));
    if (tempDebounceRef.current) clearTimeout(tempDebounceRef.current);
    tempDebounceRef.current = setTimeout(async () => {
      try {
        await settingsClient.update({ temperature: value });
        showToast("Temperature saved", "success");
      } catch (error) {
        console.warn(error instanceof Error ? error.message : error);
        showErrorToast("Failed to save temperature");
      }
    }, 400);
  };

  const handleExportData = async () => {
    setIsBusy(true);
    try {
      const data = await ApiClient.get<Record<string, unknown>>("/api/v1/privacy/export");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `lystra-data-export-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      showToast("Data export downloaded", "success");
    } catch (err: unknown) {
      showErrorToast(getErrorMessage(err, "Failed to export data"));
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveCustomInstructions = async () => {
    setIsBusy(true);
    try {
      const res = await settingsClient.update({
        expertise_level: settings.expertise_level,
        preferred_length: settings.preferred_length,
        tone: settings.tone,
        custom_instructions: settings.custom_instructions,
      });
      if (res?.settings) setSettings({ ...DEFAULT_USER_SETTINGS, ...res.settings });
      showToast("Custom instructions saved", "success");
    } catch (err: unknown) {
      showErrorToast(getErrorMessage(err, "Failed to save custom instructions"));
    } finally {
      setIsBusy(false);
    }
  };

  const handleClearPreferences = async () => {
    setIsBusy(true);
    try {
      await settingsClient.clearPreferences();
      setSettings(DEFAULT_USER_SETTINGS);
      showToast("Saved preferences cleared", "success");
    } catch (err: unknown) {
      showErrorToast(getErrorMessage(err, "Failed to clear preferences"));
    } finally {
      setIsBusy(false);
    }
  };

  const handleDeleteChatHistory = async () => {
    if (!confirm("Permanently delete all your chat history? This cannot be undone.")) return;
    setIsBusy(true);
    try {
      await settingsClient.deleteChatHistory();
      clearChat();
      window.dispatchEvent(new Event("lystra-refresh-conversations"));
      showToast("Chat history deleted", "success");
    } catch (err: unknown) {
      showErrorToast(getErrorMessage(err, "Failed to delete chat history"));
    } finally {
      setIsBusy(false);
    }
  };

  const handleDeleteAccount = async () => {
    const confirmation = window.prompt('This permanently deactivates your account and queues your data for deletion. Type DELETE to continue.');
    if (confirmation !== "DELETE") return;
    setIsBusy(true);
    try {
      await settingsClient.deleteAccount();
      clearChat();
      await logout();
    } catch (err: unknown) {
      showErrorToast(getErrorMessage(err, "Failed to delete account"));
    } finally {
      setIsBusy(false);
    }
  };

  const tabs = [
    {
      section: "Account",
      items: [
        { id: "profile", label: "Profile", icon: User },
        { id: "api", label: "Security Keys", icon: Key },
      ],
    },
    {
      section: "Preferences",
      items: [
        { id: "ai", label: "AI & Custom Instructions", icon: Cpu },
        { id: "appearance", label: "Appearance", icon: Palette },
      ],
    },
    {
      section: "Privacy & Data",
      items: [
        { id: "memory", label: "Privacy & Data Controls", icon: Database },
        { id: "tools", label: "Plugins Tools", icon: Wrench },
      ],
    },
  ];

  return (
    <div className="flex-1 overflow-y-auto custom-scrollbar flex bg-[var(--bg-base)]">
      {/* Settings Sidebar */}
      <div className="w-64 border-r border-[var(--border-subtle)] p-6 hidden md:block bg-[var(--bg-elevated)]">
        <h2 className="text-xl font-bold text-[var(--text-primary)] mb-6">Settings</h2>
        <nav className="space-y-6">
          {tabs.map((group, idx) => (
            <div key={idx} className="space-y-2">
              <div className="px-3 text-xs font-bold text-[var(--text-tertiary)] uppercase tracking-wider">{group.section}</div>
              <div className="space-y-1">
                {group.items.map((tab) => (
                  <button
                    key={tab.id}
                    onClick={() => setActiveTab(tab.id)}
                    className={clsx(
                      "w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors",
                      activeTab === tab.id
                        ? "bg-[var(--accent-primary)]/10 text-[var(--accent-primary)]"
                        : "text-[var(--text-secondary)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)]"
                    )}
                  >
                    <tab.icon className="w-4 h-4" />
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </nav>
      </div>

      {/* Settings Content */}
      <div className="flex-1 p-6 md:p-10 max-w-3xl">
        {/* Mobile Nav */}
        <div className="md:hidden mb-8 overflow-x-auto hide-scrollbar flex gap-2">
          {tabs.flatMap((g) => g.items).map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={clsx(
                "flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium whitespace-nowrap transition-colors border",
                activeTab === tab.id
                  ? "bg-primary/20 text-primary border-primary/30"
                  : "bg-black/30 text-text-secondary border-white/5"
              )}
            >
              <tab.icon className="w-4 h-4" />
              {tab.label}
            </button>
          ))}
        </div>

        {activeTab === "ai" && (
          <div className="space-y-8 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">AI &amp; Custom Instructions</h3>
              <p className="text-text-muted text-sm">
                Personalize LYSTRA&apos;s executive communication style, expertise level, and custom rules.
              </p>
            </div>

            {/* Custom Instructions Card */}
            <div className="glass-card p-6 space-y-5">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="space-y-2">
                  <label htmlFor="settings-expertise" className="text-sm font-medium text-white">
                    Role / Expertise
                  </label>
                  <select
                    id="settings-expertise"
                    value={settings.expertise_level}
                    onChange={(e) => updateSetting("expertise_level", e.target.value)}
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                  >
                    <option value="general">General Professional</option>
                    <option value="beginner">Beginner</option>
                    <option value="software_engineer">Software Engineer</option>
                    <option value="business_executive">Business Executive</option>
                    <option value="data_analyst">Data Analyst</option>
                    <option value="researcher">Researcher / Student</option>
                  </select>
                </div>

                <div className="space-y-2">
                  <label htmlFor="settings-length" className="text-sm font-medium text-white">
                    Preferred Length
                  </label>
                  <select
                    id="settings-length"
                    value={settings.preferred_length}
                    onChange={(e) => updateSetting("preferred_length", e.target.value)}
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                  >
                    <option value="concise">Concise / TL;DR</option>
                    <option value="balanced">Balanced</option>
                    <option value="detailed">Detailed</option>
                  </select>
                </div>

                <div className="space-y-2">
                  <label htmlFor="settings-tone" className="text-sm font-medium text-white">
                    Tone
                  </label>
                  <select
                    id="settings-tone"
                    value={settings.tone}
                    onChange={(e) => updateSetting("tone", e.target.value)}
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                  >
                    <option value="executive">Executive &amp; Polished</option>
                    <option value="formal">Formal</option>
                    <option value="direct">Direct &amp; Crisp</option>
                    <option value="analytical">Analytical</option>
                  </select>
                </div>
              </div>

              <div className="space-y-2">
                <label htmlFor="settings-custom-instructions" className="text-sm font-medium text-white">
                  Custom Instructions
                </label>
                <textarea
                  id="settings-custom-instructions"
                  rows={4}
                  maxLength={2000}
                  value={settings.custom_instructions}
                  onChange={(e) => setSettings({ ...settings, custom_instructions: e.target.value })}
                  placeholder='e.g. "Always provide Python examples. Focus on ROI and strategic impact."'
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white placeholder:text-text-muted/50 focus:outline-none focus:border-primary/50 resize-none"
                />
              </div>

              <div className="flex items-center justify-between pt-2">
                <button
                  type="button"
                  onClick={handleClearPreferences}
                  disabled={isBusy}
                  className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-error hover:bg-error/10 border border-error/20 transition-colors disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Clear Preferences
                </button>
                <button
                  type="button"
                  onClick={handleSaveCustomInstructions}
                  disabled={isBusy}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-medium bg-primary hover:bg-primary/90 text-white transition-colors disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  Save Custom Instructions
                </button>
              </div>
            </div>

            {/* Model & Generation Parameters */}
            <div className="glass-card p-6 space-y-6">
              <div className="space-y-2">
                <label className="text-sm font-medium text-white">Default Model</label>
                <select
                  value={settings.default_model}
                  onChange={(e) => updateSetting("default_model", e.target.value)}
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                >
                  {!Array.isArray(models) || models.length === 0 ? (
                    <option value="">Loading models...</option>
                  ) : (
                    models.map((m) => (
                      <option key={m.id || m.name} value={m.id || m.name}>
                        {m.name || m.id}
                      </option>
                    ))
                  )}
                </select>
              </div>

              <div className="space-y-4">
                <div className="flex justify-between items-center">
                  <label className="text-sm font-medium text-white">Temperature (Creativity)</label>
                  <span className="text-sm text-primary font-mono bg-primary/10 px-2 py-0.5 rounded">{settings.temperature}</span>
                </div>
                <input
                  type="range"
                  min="0"
                  max="2"
                  step="0.1"
                  aria-label="Temperature (Creativity)"
                  value={settings.temperature}
                  onChange={(e) => handleTemperatureChange(parseFloat(e.target.value))}
                  className="w-full accent-primary"
                />
                <div className="flex justify-between text-xs text-text-muted">
                  <span>Precise</span>
                  <span>Creative</span>
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === "memory" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">Privacy &amp; Data Controls</h3>
              <p className="text-text-muted text-sm">
                Manage your stored personalization preferences and conversation history in accordance with GDPR and India&apos;s DPDP Act.
              </p>
            </div>

            <div className="glass-card p-6 space-y-5">
              <div className="flex items-start gap-3 p-4 rounded-xl bg-primary/5 border border-primary/20">
                <ShieldCheck className="w-5 h-5 text-primary shrink-0 mt-0.5" />
                <div className="text-xs text-text-secondary leading-relaxed">
                  <strong className="text-white block mb-1">Consent Disclosure</strong>
                  Your profile preferences and custom instructions are stored solely to personalize your AI responses.
                  Read our full{" "}
                  <Link href="/privacy" className="text-primary underline underline-offset-2">
                    Privacy Policy
                  </Link>{" "}
                  and{" "}
                  <Link href="/terms" className="text-primary underline underline-offset-2">
                    Terms of Use
                  </Link>
                  .
                </div>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-2 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-semibold text-white">Export My Data</h4>
                  <p className="text-xs text-text-muted">
                    Download a JSON archive of your profile, conversations, memories, and preferences.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleExportData}
                  disabled={isBusy}
                  className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-xs font-medium bg-white/5 hover:bg-primary/15 text-text-primary hover:text-primary border border-white/10 hover:border-primary/30 transition-colors shrink-0 disabled:opacity-50"
                >
                  <Download className="w-3.5 h-3.5" aria-hidden="true" />
                  Export JSON
                </button>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-semibold text-white">Clear Preferences</h4>
                  <p className="text-xs text-text-muted">
                    Remove your saved role, length, tone, and custom instructions.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleClearPreferences}
                  disabled={isBusy}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-white/5 hover:bg-error/15 text-text-primary hover:text-error border border-white/10 hover:border-error/30 transition-colors shrink-0 disabled:opacity-50"
                >
                  Clear Preferences
                </button>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-error/20">
                <div>
                  <h4 className="text-sm font-semibold text-error">Delete Account</h4>
                  <p className="text-xs text-text-muted">
                    Deactivate your account, revoke the current session, and queue stored data for deletion.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleDeleteAccount}
                  disabled={isBusy}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-error/15 hover:bg-error text-error hover:text-white border border-error/30 transition-colors shrink-0 disabled:opacity-50"
                >
                  Delete Account
                </button>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-semibold text-white">Delete Chat History</h4>
                  <p className="text-xs text-text-muted">
                    Permanently erase all saved conversations and messages from the database.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleDeleteChatHistory}
                  disabled={isBusy}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-error/15 hover:bg-error text-error hover:text-white border border-error/30 transition-colors shrink-0 disabled:opacity-50"
                >
                  Delete Chat History
                </button>
              </div>
            </div>
          </div>
        )}

        {activeTab === "profile" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">Profile</h3>
              <p className="text-text-muted text-sm">Manage your account identity and password.</p>
            </div>
            <form onSubmit={handleSaveProfile} className="glass-card p-6 space-y-5">
              <div className="space-y-2">
                <label htmlFor="profile-email" className="text-sm font-medium text-white">Email</label>
                <input
                  id="profile-email"
                  type="email"
                  value={user?.email || ""}
                  disabled
                  className="w-full bg-black/30 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-text-muted cursor-not-allowed"
                />
              </div>
              <div className="space-y-2">
                <label htmlFor="profile-display-name" className="text-sm font-medium text-white">Display Name</label>
                <input
                  id="profile-display-name"
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Your name"
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <label htmlFor="profile-location" className="text-sm font-medium text-white">City / Location (optional)</label>
                  <input
                    id="profile-location"
                    type="text"
                    maxLength={120}
                    value={userLocation}
                    onChange={(e) => setUserLocation(e.target.value)}
                    placeholder="e.g., Austin, TX"
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="space-y-2">
                  <label htmlFor="profile-timezone" className="text-sm font-medium text-white">Timezone (IANA, optional)</label>
                  <input
                    id="profile-timezone"
                    type="text"
                    maxLength={64}
                    value={userTimezone}
                    onChange={(e) => setUserTimezone(e.target.value)}
                    placeholder="e.g., UTC or America/New_York"
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                  />
                </div>
              </div>
              <div className="space-y-2">
                <label htmlFor="profile-new-password" className="text-sm font-medium text-white">New Password (optional)</label>
                <input
                  id="profile-new-password"
                  type="password"
                  minLength={8}
                  maxLength={72}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Leave blank to keep current password"
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                />
              </div>
              <div className="flex justify-end pt-2">
                <button
                  type="submit"
                  disabled={isBusy}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-medium bg-primary hover:bg-primary/90 text-white transition-colors disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" aria-hidden="true" />
                  Save Profile
                </button>
              </div>
            </form>
          </div>
        )}

        {activeTab === "api" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">Security &amp; Session</h3>
              <p className="text-text-muted text-sm">Authentication uses HTTP-only cookies with automatic token rotation and revocation on sign-out.</p>
            </div>
            <div className="glass-card p-6 space-y-5">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <h4 className="text-sm font-semibold text-white">Active Session</h4>
                  <p className="text-xs text-text-muted">{user ? `Signed in as ${user.email}` : "Not signed in"}</p>
                </div>
                <span className="px-2.5 py-1 rounded-full text-xs font-medium bg-success/10 text-success border border-success/20">
                  HTTP-only JWT
                </span>
              </div>
              <div className="flex items-center justify-between gap-4 pt-4 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-semibold text-white">Sign Out</h4>
                  <p className="text-xs text-text-muted">Revokes your current access and refresh tokens on the server.</p>
                </div>
                <button
                  type="button"
                  onClick={() => void logout()}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-white/5 hover:bg-error/15 text-text-primary hover:text-error border border-white/10 hover:border-error/30 transition-colors"
                >
                  Sign Out
                </button>
              </div>
            </div>
          </div>
        )}

        {activeTab === "appearance" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">Appearance</h3>
              <p className="text-text-muted text-sm">Customize reading density for the LYSTRA workspace.</p>
            </div>
            <div className="glass-card p-6 space-y-5">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <h4 className="text-sm font-semibold text-white">Theme</h4>
                  <p className="text-xs text-text-muted">High-contrast dark theme is active by default.</p>
                </div>
                <span className="px-3 py-1 rounded-lg text-xs font-medium bg-primary/10 text-primary border border-primary/20">Dark</span>
              </div>
              <div className="space-y-2 pt-4 border-t border-white/10">
                <h4 className="text-sm font-semibold text-white">Message Density</h4>
                <div className="flex gap-2">
                  {(["comfortable", "compact"] as const).map((option) => (
                    <button
                      key={option}
                      type="button"
                      onClick={() => handleDensityChange(option)}
                      className={clsx(
                        "px-4 py-2 rounded-lg text-xs font-medium capitalize border transition-colors",
                        density === option
                          ? "bg-primary/20 text-primary border-primary/30"
                          : "bg-black/30 text-text-secondary border-white/10 hover:bg-white/5"
                      )}
                    >
                      {option}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === "tools" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">Plugins &amp; Tools</h3>
              <p className="text-text-muted text-sm">Available backend tools and their effective permission levels for your account.</p>
            </div>
            <div className="glass-card p-6 space-y-3">
              {!toolsLoaded ? (
                <p className="text-sm text-text-muted">Loading tools...</p>
              ) : toolsList.length === 0 ? (
                <p className="text-sm text-text-muted">No tools reported by the backend.</p>
              ) : (
                toolsList.map((tool) => {
                  const perm = permissions[tool.name];
                  return (
                    <div key={tool.name} className="flex items-start justify-between gap-4 py-3 border-b border-white/5 last:border-b-0">
                      <div className="min-w-0">
                        <h4 className="text-sm font-semibold text-white font-mono">{tool.name}</h4>
                        {tool.description && (
                          <p className="text-xs text-text-muted mt-0.5">{tool.description}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {tool.risk_level && (
                          <span className="px-2 py-0.5 rounded text-[11px] uppercase bg-white/5 text-text-secondary border border-white/10">
                            {tool.risk_level}
                          </span>
                        )}
                        <span className="px-2 py-0.5 rounded text-[11px] bg-primary/10 text-primary border border-primary/20">
                          {perm?.requires_approval ? "Approval required" : perm?.is_allowed === false ? "Blocked" : "Default"}
                        </span>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
