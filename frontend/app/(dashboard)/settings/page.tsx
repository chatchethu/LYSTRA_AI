"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import {
  User,
  SlidersHorizontal,
  Database,
  Save,
  RotateCcw,
  ShieldCheck,
  Download,
  Brain,
  LogOut,
  ArrowLeft,
  Eye,
  EyeOff,
  AlertTriangle,
  X,
} from "lucide-react";
import clsx from "clsx";
import { ApiClient, fetchApi } from "@/lib/api/client";
import {
  DEFAULT_USER_SETTINGS,
  LengthOption,
  ToneOption,
  UserSettingsData,
  settingsClient,
} from "@/lib/api/settings";
import { useAuth } from "@/components/auth/AuthProvider";
import { useChatStore } from "@/store/chatStore";
import { useToast } from "@/components/ui/ToastContext";

interface UserProfile {
  id: string;
  email: string;
  username: string;
  display_name?: string | null;
}

interface AiPrefState {
  tone: ToneOption;
  length: LengthOption;
  follow_up_suggestions: boolean;
  web_search_enabled: boolean;
  custom_instructions: string;
}

type SettingsTab = "profile" | "ai" | "privacy";
type DangerModalKind = "clear_chats" | "reset_brain" | "delete_account" | null;

const TONE_OPTIONS: { value: ToneOption; label: string }[] = [
  { value: "concise", label: "Concise" },
  { value: "balanced", label: "Balanced" },
  { value: "casual", label: "Casual" },
];

const LENGTH_OPTIONS: { value: LengthOption; label: string }[] = [
  { value: "short", label: "Short" },
  { value: "standard", label: "Standard" },
  { value: "detailed", label: "Detailed" },
];

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>("profile");
  const [pendingTab, setPendingTab] = useState<SettingsTab | null>(null);
  const [dangerModal, setDangerModal] = useState<DangerModalKind>(null);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [isBusy, setIsBusy] = useState(false);

  const { showErrorToast, showToast } = useToast();
  const { user, logout, login } = useAuth();
  const clearChat = useChatStore((state) => state.clearChat);

  const [settings, setSettings] = useState<UserSettingsData>(DEFAULT_USER_SETTINGS);
  const [savedAiPrefs, setSavedAiPrefs] = useState<AiPrefState>({
    tone: DEFAULT_USER_SETTINGS.tone,
    length: DEFAULT_USER_SETTINGS.length,
    follow_up_suggestions: DEFAULT_USER_SETTINGS.follow_up_suggestions,
    web_search_enabled: DEFAULT_USER_SETTINGS.web_search_enabled,
    custom_instructions: DEFAULT_USER_SETTINGS.custom_instructions,
  });

  const [displayName, setDisplayName] = useState(user?.display_name || user?.username || "");
  const [savedDisplayName, setSavedDisplayName] = useState(user?.display_name || user?.username || "");
  const [userLocation, setUserLocation] = useState("");
  const [savedLocation, setSavedLocation] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [memoryCount, setMemoryCount] = useState<number | null>(null);

  useEffect(() => {
    let active = true;

    ApiClient.get<UserProfile>("/api/v1/auth/me")
      .then((profile) => {
        if (!active) return;
        login(profile);
        const nextName = profile.display_name || profile.username || "";
        setDisplayName(nextName);
        setSavedDisplayName(nextName);
      })
      .catch((error: unknown) =>
        console.warn("Failed to load account profile:", error instanceof Error ? error.message : error)
      );

    settingsClient
      .get()
      .then((res) => {
        if (!active || !res?.settings) return;
        const merged = { ...DEFAULT_USER_SETTINGS, ...res.settings };
        setSettings(merged);
        setSavedAiPrefs({
          tone: merged.tone,
          length: merged.length,
          follow_up_suggestions: merged.follow_up_suggestions,
          web_search_enabled: merged.web_search_enabled,
          custom_instructions: merged.custom_instructions || "",
        });
        const loc = merged.default_location || "";
        setUserLocation(loc);
        setSavedLocation(loc);
        if (user?.id) {
          login({
            ...user,
            default_location: loc,
          });
        }
      })
      .catch((error: unknown) => console.warn(error instanceof Error ? error.message : error));

    settingsClient
      .getPrivacySummary()
      .then((summary) => {
        if (active && typeof summary?.active_memory_vectors === "number") {
          setMemoryCount(summary.active_memory_vectors);
        }
      })
      .catch(() => {});

    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const isPasswordInvalid = newPassword.length > 0 && (newPassword.length < 8 || newPassword.length > 72);

  const isProfileDirty =
    displayName.trim() !== savedDisplayName.trim() ||
    userLocation.trim() !== savedLocation.trim() ||
    newPassword.length > 0;

  const isAiDirty =
    settings.tone !== savedAiPrefs.tone ||
    settings.length !== savedAiPrefs.length ||
    settings.follow_up_suggestions !== savedAiPrefs.follow_up_suggestions ||
    settings.web_search_enabled !== savedAiPrefs.web_search_enabled ||
    settings.custom_instructions.trim() !== savedAiPrefs.custom_instructions.trim();

  const hasUnsavedInCurrentTab =
    (activeTab === "profile" && isProfileDirty) ||
    (activeTab === "ai" && isAiDirty);

  const handleTabClick = (nextTab: SettingsTab) => {
    if (nextTab === activeTab) return;
    if (hasUnsavedInCurrentTab) {
      setPendingTab(nextTab);
      return;
    }
    setActiveTab(nextTab);
  };

  const confirmDiscardAndSwitch = () => {
    if (!pendingTab) return;
    if (activeTab === "profile") {
      setDisplayName(savedDisplayName);
      setUserLocation(savedLocation);
      setNewPassword("");
    } else if (activeTab === "ai") {
      setSettings((prev) => ({
        ...prev,
        tone: savedAiPrefs.tone,
        length: savedAiPrefs.length,
        follow_up_suggestions: savedAiPrefs.follow_up_suggestions,
        web_search_enabled: savedAiPrefs.web_search_enabled,
        custom_instructions: savedAiPrefs.custom_instructions,
      }));
    }
    setActiveTab(pendingTab);
    setPendingTab(null);
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isProfileDirty || isPasswordInvalid) return;
    setIsBusy(true);
    try {
      const cleanName = displayName.trim();
      const cleanLoc = userLocation.trim();
      const payload: { display_name: string | null; password?: string } = {
        display_name: cleanName || null,
      };
      if (newPassword) {
        payload.password = newPassword;
      }

      const updated = await fetchApi<UserProfile>("/api/v1/auth/me", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await settingsClient.update({
        default_location: cleanLoc,
      });

      const resolvedName = updated?.display_name || updated?.username || cleanName;
      login({
        ...(updated?.id ? updated : (user || { id: "", email: "", username: "" })),
        display_name: updated?.display_name ?? (cleanName || null),
        default_location: cleanLoc,
      });

      setDisplayName(resolvedName);
      setSavedDisplayName(resolvedName);
      setUserLocation(cleanLoc);
      setSavedLocation(cleanLoc);
      setNewPassword("");
      setShowPassword(false);
      showToast("Profile updated", "success");
    } catch {
      showErrorToast("Failed to save — try again");
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveAiPreferences = async () => {
    if (!isAiDirty) return;
    setIsBusy(true);
    try {
      const cleanCustom = settings.custom_instructions.trim().slice(0, 500);
      const res = await settingsClient.update({
        tone: settings.tone,
        length: settings.length,
        follow_up_suggestions: settings.follow_up_suggestions,
        web_search_enabled: settings.web_search_enabled,
        custom_instructions: cleanCustom,
      });
      const merged = res?.settings
        ? { ...DEFAULT_USER_SETTINGS, ...res.settings }
        : { ...settings, custom_instructions: cleanCustom };
      setSettings(merged);
      setSavedAiPrefs({
        tone: merged.tone,
        length: merged.length,
        follow_up_suggestions: merged.follow_up_suggestions,
        web_search_enabled: merged.web_search_enabled,
        custom_instructions: merged.custom_instructions || "",
      });
      showToast("Preferences saved", "success");
    } catch {
      showErrorToast("Failed to save — try again");
    } finally {
      setIsBusy(false);
    }
  };

  const handleResetAiPreferences = async () => {
    setIsBusy(true);
    try {
      const res = await settingsClient.clearPreferences();
      const merged: UserSettingsData = res?.settings
        ? { ...DEFAULT_USER_SETTINGS, ...res.settings }
        : {
            ...settings,
            tone: "balanced",
            length: "standard",
            follow_up_suggestions: true,
            web_search_enabled: true,
            custom_instructions: "",
          };
      setSettings(merged);
      setSavedAiPrefs({
        tone: "balanced",
        length: "standard",
        follow_up_suggestions: true,
        web_search_enabled: true,
        custom_instructions: "",
      });
      showToast("Preferences reset to defaults", "success");
    } catch {
      showErrorToast("Failed to save — try again");
    } finally {
      setIsBusy(false);
    }
  };

  const handleToggleAutoLearn = async () => {
    const previous = settings.memory_auto_learn;
    const next = !previous;
    setSettings((prev) => ({ ...prev, memory_auto_learn: next }));
    try {
      const res = await settingsClient.update({ memory_auto_learn: next });
      if (res?.settings) {
        setSettings((prev) => ({ ...prev, ...res.settings }));
      }
      showToast(next ? "Auto-learn memories enabled" : "Auto-learn memories paused", "success");
    } catch {
      setSettings((prev) => ({ ...prev, memory_auto_learn: previous }));
      showErrorToast("Failed to save — try again");
    }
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
    } catch {
      showErrorToast("Failed to export data — try again");
    } finally {
      setIsBusy(false);
    }
  };

  const handleConfirmDangerAction = async () => {
    if (!dangerModal) return;
    setIsBusy(true);
    try {
      if (dangerModal === "clear_chats") {
        await settingsClient.deleteChatHistory();
        clearChat();
        window.dispatchEvent(new Event("lystra-refresh-conversations"));
        showToast("All chats cleared", "success");
      } else if (dangerModal === "reset_brain") {
        await settingsClient.resetMemories();
        setMemoryCount(0);
        showToast("All memories cleared", "success");
      } else if (dangerModal === "delete_account") {
        if (deleteConfirmText.trim() !== "DELETE") {
          setIsBusy(false);
          return;
        }
        await settingsClient.deleteAccount();
        clearChat();
        await logout();
        return;
      }
      setDangerModal(null);
      setDeleteConfirmText("");
    } catch {
      showErrorToast("Action failed — try again");
    } finally {
      setIsBusy(false);
    }
  };

  const tabs: { id: SettingsTab; label: string; icon: typeof User }[] = [
    { id: "profile", label: "General & Profile", icon: User },
    { id: "ai", label: "AI Preferences", icon: SlidersHorizontal },
    { id: "privacy", label: "Privacy & Data", icon: Database },
  ];

  return (
    <div className="flex-1 overflow-y-auto custom-scrollbar flex bg-[var(--bg-base)]">
      {/* Settings Sidebar */}
      <div className="w-64 border-r border-[var(--border-subtle)] p-6 hidden md:flex md:flex-col bg-[var(--bg-elevated)]">
        <Link
          href="/chat"
          className="inline-flex items-center gap-2 text-xs font-medium text-[var(--text-secondary)] hover:text-white mb-5 transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
          Back to LYSTRA
        </Link>
        <h2 className="text-xl font-bold text-[var(--text-primary)] mb-5">Settings</h2>
        <nav className="space-y-1.5">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => handleTabClick(tab.id)}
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
        </nav>
      </div>

      {/* Settings Content */}
      <div className="flex-1 p-6 md:p-10 max-w-3xl">
        {/* Mobile Back + Nav */}
        <div className="md:hidden mb-6 space-y-4">
          <Link
            href="/chat"
            className="inline-flex items-center gap-2 text-xs font-medium text-text-secondary hover:text-white transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
            Back to LYSTRA
          </Link>
          <div className="overflow-x-auto hide-scrollbar flex gap-2">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => handleTabClick(tab.id)}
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
        </div>

        {activeTab === "profile" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">General &amp; Profile</h3>
              <p className="text-text-muted text-sm">
                Manage your display name, default city, and password. Timezone and local clock are handled automatically.
              </p>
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

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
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
                <div className="space-y-2">
                  <label htmlFor="profile-location" className="text-sm font-medium text-white">Default City / Location (optional)</label>
                  <input
                    id="profile-location"
                    type="text"
                    maxLength={120}
                    value={userLocation}
                    onChange={(e) => setUserLocation(e.target.value)}
                    placeholder="e.g., Bengaluru"
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-primary/50"
                  />
                </div>
              </div>

              {/* Change Password + Show/Hide Eye Toggle + Validation */}
              <div className="space-y-2">
                <label htmlFor="profile-new-password" className="text-sm font-medium text-white">Change Password (optional)</label>
                <div className="relative">
                  <input
                    id="profile-new-password"
                    type={showPassword ? "text" : "password"}
                    maxLength={72}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Minimum 8 characters (leave blank to keep current)"
                    className={clsx(
                      "w-full bg-black/40 border rounded-lg px-4 py-2.5 pr-11 text-sm text-white focus:outline-none",
                      isPasswordInvalid
                        ? "border-error/60 focus:border-error"
                        : "border-white/10 focus:border-primary/50"
                    )}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-text-muted hover:text-white transition-colors"
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
                {isPasswordInvalid && (
                  <p className="text-xs text-error">Password must be between 8 and 72 characters.</p>
                )}
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-white/10">
                <button
                  type="button"
                  onClick={() => void logout()}
                  className="inline-flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-text-secondary hover:text-error hover:bg-error/10 border border-white/10 hover:border-error/30 transition-colors"
                >
                  <LogOut className="w-3.5 h-3.5" aria-hidden="true" />
                  Sign Out
                </button>
                <button
                  type="submit"
                  disabled={!isProfileDirty || isPasswordInvalid || isBusy}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-medium bg-primary hover:bg-primary/90 text-white transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <Save className="w-3.5 h-3.5" aria-hidden="true" />
                  Save Changes
                </button>
              </div>
            </form>
          </div>
        )}

        {activeTab === "ai" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">AI Preferences</h3>
              <p className="text-text-muted text-sm">
                Control LYSTRA&apos;s tone, length, follow-up suggestions, live web browsing, and custom rules.
              </p>
            </div>

            <div className="glass-card p-6 space-y-6">
              {/* Response Tone */}
              <div className="space-y-2.5">
                <label className="block text-sm font-medium text-white">Response Tone</label>
                <div className="grid grid-cols-3 gap-2" role="group" aria-label="Response Tone">
                  {TONE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setSettings((prev) => ({ ...prev, tone: opt.value }))}
                      aria-pressed={settings.tone === opt.value}
                      className={clsx(
                        "px-3 py-2.5 rounded-lg text-xs font-medium border transition-colors",
                        settings.tone === opt.value
                          ? "bg-primary/20 text-primary border-primary/40"
                          : "bg-black/40 text-text-secondary border-white/10 hover:bg-white/5 hover:text-white"
                      )}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Response Length */}
              <div className="space-y-2.5">
                <label className="block text-sm font-medium text-white">Response Length</label>
                <div className="grid grid-cols-3 gap-2" role="group" aria-label="Response Length">
                  {LENGTH_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setSettings((prev) => ({ ...prev, length: opt.value }))}
                      aria-pressed={settings.length === opt.value}
                      className={clsx(
                        "px-3 py-2.5 rounded-lg text-xs font-medium border transition-colors",
                        settings.length === opt.value
                          ? "bg-primary/20 text-primary border-primary/40"
                          : "bg-black/40 text-text-secondary border-white/10 hover:bg-white/5 hover:text-white"
                      )}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Follow-Up Suggestions Toggle */}
              <div className="flex items-center justify-between gap-4 pt-2 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-medium text-white">Follow-Up Suggestions</h4>
                  <p className="text-xs text-text-muted">
                    Controls whether LYSTRA adds a follow-up question at the end of answers.
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={settings.follow_up_suggestions}
                  aria-label="Toggle follow-up suggestions"
                  onClick={() =>
                    setSettings((prev) => ({ ...prev, follow_up_suggestions: !prev.follow_up_suggestions }))
                  }
                  className={clsx(
                    "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border transition-colors",
                    settings.follow_up_suggestions
                      ? "bg-primary border-primary/50"
                      : "bg-white/10 border-white/20"
                  )}
                >
                  <span
                    className={clsx(
                      "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition",
                      settings.follow_up_suggestions ? "translate-x-5" : "translate-x-0.5"
                    )}
                  />
                </button>
              </div>

              {/* Live Web & Visuals Toggle (Auto / Off) */}
              <div className="flex items-center justify-between gap-4 pt-2 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-medium text-white">Live Web &amp; Visuals</h4>
                  <p className="text-xs text-text-muted">
                    Auto uses the smart router for live web search and image carousels; Off skips web calls for fast replies.
                  </p>
                </div>
                <div className="inline-flex rounded-lg border border-white/10 bg-black/40 p-0.5">
                  <button
                    type="button"
                    onClick={() => setSettings((prev) => ({ ...prev, web_search_enabled: true }))}
                    className={clsx(
                      "px-3 py-1 rounded-md text-xs font-medium transition-colors",
                      settings.web_search_enabled
                        ? "bg-primary text-white"
                        : "text-text-secondary hover:text-white"
                    )}
                  >
                    Auto
                  </button>
                  <button
                    type="button"
                    onClick={() => setSettings((prev) => ({ ...prev, web_search_enabled: false }))}
                    className={clsx(
                      "px-3 py-1 rounded-md text-xs font-medium transition-colors",
                      !settings.web_search_enabled
                        ? "bg-white/15 text-white"
                        : "text-text-secondary hover:text-white"
                    )}
                  >
                    Off
                  </button>
                </div>
              </div>

              {/* Custom Instructions */}
              <div className="space-y-2 pt-2 border-t border-white/10">
                <div className="flex items-center justify-between">
                  <label htmlFor="settings-custom-instructions" className="text-sm font-medium text-white">
                    Custom Instructions
                  </label>
                  <span className="text-xs text-text-muted font-mono">
                    {settings.custom_instructions.length} / 500
                  </span>
                </div>
                <textarea
                  id="settings-custom-instructions"
                  rows={4}
                  maxLength={500}
                  value={settings.custom_instructions}
                  onChange={(e) =>
                    setSettings((prev) => ({ ...prev, custom_instructions: e.target.value.slice(0, 500) }))
                  }
                  placeholder='e.g. "Always answer in concise bullet points. Include runnable code snippets when explaining APIs."'
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-4 py-2.5 text-sm text-white placeholder:text-text-muted/50 focus:outline-none focus:border-primary/50 resize-none"
                />
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-white/10">
                <button
                  type="button"
                  onClick={handleResetAiPreferences}
                  disabled={isBusy}
                  className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-text-secondary hover:text-error hover:bg-error/10 border border-white/10 hover:border-error/25 transition-colors disabled:opacity-50"
                >
                  <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                  Reset
                </button>
                <button
                  type="button"
                  onClick={handleSaveAiPreferences}
                  disabled={!isAiDirty || isBusy}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-medium bg-primary hover:bg-primary/90 text-white transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <Save className="w-3.5 h-3.5" aria-hidden="true" />
                  Save
                </button>
              </div>
            </div>
          </div>
        )}

        {activeTab === "privacy" && (
          <div className="space-y-6 animate-fadeIn">
            <div>
              <h3 className="text-2xl font-bold text-white mb-2">Privacy &amp; Data</h3>
              <p className="text-text-muted text-sm">
                Control memory auto-learning, manage LYSTRA Brain, export your archive, or reset stored data.
              </p>
            </div>

            <div className="glass-card p-6 space-y-5">
              <div className="flex items-start gap-3 p-4 rounded-xl bg-primary/5 border border-primary/20">
                <ShieldCheck className="w-5 h-5 text-primary shrink-0 mt-0.5" />
                <div className="text-xs text-text-secondary leading-relaxed">
                  <strong className="text-white block mb-1">Consent Disclosure</strong>
                  Your preferences and memories are stored solely to personalize your AI responses. Read our{" "}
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

              {/* Auto-Learn Memories Toggle */}
              <div className="flex items-center justify-between gap-4 pt-2 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-semibold text-white">Auto-Learn Memories</h4>
                  <p className="text-xs text-text-muted">
                    Pauses automatic memory saving into LYSTRA Brain without deleting existing memories.
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={settings.memory_auto_learn}
                  aria-label="Toggle auto-learn memories"
                  onClick={() => void handleToggleAutoLearn()}
                  className={clsx(
                    "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border transition-colors",
                    settings.memory_auto_learn
                      ? "bg-primary border-primary/50"
                      : "bg-white/10 border-white/20"
                  )}
                >
                  <span
                    className={clsx(
                      "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition",
                      settings.memory_auto_learn ? "translate-x-5" : "translate-x-0.5"
                    )}
                  />
                </button>
              </div>

              {/* Memory Matrix Shortcut */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-white/10">
                <div>
                  <div className="flex items-center gap-2">
                    <h4 className="text-sm font-semibold text-white">Memory Matrix</h4>
                    {memoryCount !== null && (
                      <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-primary/15 text-primary border border-primary/25">
                        {memoryCount} {memoryCount === 1 ? "saved memory" : "saved memories"}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-text-muted mt-0.5">
                    Review, edit, or delete individual facts stored in LYSTRA Brain.
                  </p>
                </div>
                <Link
                  href="/brain"
                  className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-xs font-medium bg-primary/15 hover:bg-primary/25 text-primary border border-primary/30 transition-colors shrink-0"
                >
                  <Brain className="w-3.5 h-3.5" aria-hidden="true" />
                  Open LYSTRA Brain →
                </Link>
              </div>

              {/* Export Data */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-white/10">
                <div>
                  <h4 className="text-sm font-semibold text-white">Export Data</h4>
                  <p className="text-xs text-text-muted">
                    One-click JSON export of your profile, chats, memories, and preferences.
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
            </div>

            {/* Danger Zone */}
            <div className="rounded-2xl border border-error/30 bg-error/5 p-6 space-y-5">
              <div className="flex items-center gap-2 text-error">
                <AlertTriangle className="w-4 h-4" aria-hidden="true" />
                <h4 className="text-sm font-semibold uppercase tracking-wider">Danger Zone</h4>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-2 border-t border-error/15">
                <div>
                  <h5 className="text-sm font-semibold text-white">Clear All Chats</h5>
                  <p className="text-xs text-text-muted">
                    Deletes all conversation history while keeping saved memories intact.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setDangerModal("clear_chats")}
                  disabled={isBusy}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-error/15 hover:bg-error text-error hover:text-white border border-error/30 transition-colors shrink-0 disabled:opacity-50"
                >
                  Clear All Chats
                </button>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-error/15">
                <div>
                  <h5 className="text-sm font-semibold text-white">Clear All Memories</h5>
                  <p className="text-xs text-text-muted">
                    Wipes all LYSTRA Brain vector entries while keeping conversation history intact.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setDangerModal("reset_brain")}
                  disabled={isBusy}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-error/15 hover:bg-error text-error hover:text-white border border-error/30 transition-colors shrink-0 disabled:opacity-50"
                >
                  Clear All Memories
                </button>
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-4 border-t border-error/15">
                <div>
                  <h5 className="text-sm font-semibold text-error">Delete Account</h5>
                  <p className="text-xs text-text-muted">
                    Permanently removes your account and all stored data.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setDeleteConfirmText("");
                    setDangerModal("delete_account");
                  }}
                  disabled={isBusy}
                  className="px-4 py-2 rounded-lg text-xs font-medium bg-error hover:bg-error/90 text-white transition-colors shrink-0 disabled:opacity-50"
                >
                  Delete Account
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Unsaved Changes Guard Modal */}
      {pendingTab && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="unsaved-guard-title"
        >
          <div className="w-full max-w-md rounded-2xl bg-[#121620] border border-white/10 p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <h3 id="unsaved-guard-title" className="text-base font-bold text-white">
                Unsaved Changes
              </h3>
              <button
                type="button"
                onClick={() => setPendingTab(null)}
                aria-label="Stay on current tab"
                className="text-text-muted hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-sm text-text-secondary">
              You have unsaved changes on this tab. Discard them and switch tabs?
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setPendingTab(null)}
                className="px-4 py-2 rounded-lg text-xs font-medium text-text-secondary hover:text-white hover:bg-white/5"
              >
                Stay Here
              </button>
              <button
                type="button"
                onClick={confirmDiscardAndSwitch}
                className="px-4 py-2 rounded-lg text-xs font-medium bg-error hover:bg-error/90 text-white"
              >
                Discard &amp; Switch
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Danger Zone Confirmation Modal */}
      {dangerModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="danger-modal-title"
        >
          <div className="w-full max-w-md rounded-2xl bg-[#121620] border border-error/30 p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <h3 id="danger-modal-title" className="text-base font-bold text-white">
                {dangerModal === "clear_chats" && "Clear All Chats?"}
                {dangerModal === "reset_brain" && "Clear All Memories?"}
                {dangerModal === "delete_account" && "Delete Your Account?"}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setDangerModal(null);
                  setDeleteConfirmText("");
                }}
                aria-label="Close confirmation dialog"
                className="text-text-muted hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-sm text-text-secondary">
              {dangerModal === "clear_chats" &&
                "This permanently deletes all conversation history while keeping your saved LYSTRA Brain memories intact."}
              {dangerModal === "reset_brain" &&
                "This permanently wipes all saved LYSTRA Brain vector memories while keeping your conversation history intact."}
              {dangerModal === "delete_account" &&
                'This permanently deactivates your account and schedules all chats, files, and memory embeddings for deletion. Type "DELETE" below to confirm.'}
            </p>
            {dangerModal === "delete_account" && (
              <input
                type="text"
                value={deleteConfirmText}
                onChange={(e) => setDeleteConfirmText(e.target.value)}
                placeholder='Type DELETE to confirm'
                className="w-full bg-black/40 border border-error/40 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-error"
              />
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => {
                  setDangerModal(null);
                  setDeleteConfirmText("");
                }}
                className="px-4 py-2 rounded-lg text-xs font-medium text-text-secondary hover:text-white hover:bg-white/5"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={isBusy || (dangerModal === "delete_account" && deleteConfirmText.trim() !== "DELETE")}
                onClick={() => void handleConfirmDangerAction()}
                className="px-4 py-2 rounded-lg text-xs font-medium bg-error hover:bg-error/90 text-white disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {dangerModal === "clear_chats" && "Clear All Chats"}
                {dangerModal === "reset_brain" && "Clear All Memories"}
                {dangerModal === "delete_account" && "Delete Account"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
