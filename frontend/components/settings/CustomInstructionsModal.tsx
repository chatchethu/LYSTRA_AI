"use client";

import React, { useEffect, useState } from "react";
import { SlidersHorizontal, X, RotateCcw, Save } from "lucide-react";
import clsx from "clsx";
import { DEFAULT_USER_SETTINGS, LengthOption, ToneOption, settingsClient } from "@/lib/api/settings";
import { useAuth } from "@/components/auth/AuthProvider";
import { useToast } from "@/components/ui/ToastContext";

interface CustomInstructionsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

const TONE_OPTIONS: { value: ToneOption; label: string }[] = [
  { value: "concise", label: "Concise & Direct" },
  { value: "balanced", label: "Balanced" },
  { value: "casual", label: "Casual" },
];

const LENGTH_OPTIONS: { value: LengthOption; label: string }[] = [
  { value: "short", label: "Short" },
  { value: "standard", label: "Standard" },
  { value: "detailed", label: "Detailed" },
];

export function CustomInstructionsModal({ isOpen, onClose }: CustomInstructionsModalProps) {
  const { isAuthenticated } = useAuth();
  const { showToast, showErrorToast } = useToast();

  const [tone, setTone] = useState<ToneOption>(DEFAULT_USER_SETTINGS.tone);
  const [length, setLength] = useState<LengthOption>(DEFAULT_USER_SETTINGS.length);
  const [customInstructions, setCustomInstructions] = useState("");
  const [savedState, setSavedState] = useState({
    tone: DEFAULT_USER_SETTINGS.tone,
    length: DEFAULT_USER_SETTINGS.length,
    customInstructions: "",
  });
  const [isLoading, setIsLoading] = useState(false);
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    if (!isOpen || !isAuthenticated) return;
    let active = true;
    Promise.resolve()
      .then(() => {
        if (!active) return null;
        setIsLoading(true);
        return settingsClient.get();
      })
      .then((res) => {
        if (!active || !res?.settings) return;
        const nextTone = res.settings.tone || DEFAULT_USER_SETTINGS.tone;
        const nextLen = res.settings.length || DEFAULT_USER_SETTINGS.length;
        const nextCustom = res.settings.custom_instructions || "";
        setTone(nextTone);
        setLength(nextLen);
        setCustomInstructions(nextCustom);
        setSavedState({ tone: nextTone, length: nextLen, customInstructions: nextCustom });
      })
      .catch((err: unknown) => {
        if (active) console.warn("Failed to load custom instructions:", err instanceof Error ? err.message : err);
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isOpen, isAuthenticated]);

  if (!isOpen) return null;

  const isDirty =
    tone !== savedState.tone ||
    length !== savedState.length ||
    customInstructions.trim() !== savedState.customInstructions.trim();

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAuthenticated) {
      window.dispatchEvent(new Event("show-auth-modal"));
      onClose();
      return;
    }
    if (!isDirty) return;
    setIsSaving(true);
    try {
      const cleanCustom = customInstructions.trim().slice(0, 500);
      await settingsClient.update({
        tone,
        length,
        custom_instructions: cleanCustom,
      });
      setSavedState({ tone, length, customInstructions: cleanCustom });
      showToast("Saved", "success");
      onClose();
    } catch (err: unknown) {
      showErrorToast(err instanceof Error && err.message ? err.message : "Failed to save preferences");
    } finally {
      setIsSaving(false);
    }
  };

  const handleClear = async () => {
    if (!isAuthenticated) return;
    setIsSaving(true);
    try {
      await settingsClient.clearPreferences();
      setTone(DEFAULT_USER_SETTINGS.tone);
      setLength(DEFAULT_USER_SETTINGS.length);
      setCustomInstructions("");
      setSavedState({
        tone: DEFAULT_USER_SETTINGS.tone,
        length: DEFAULT_USER_SETTINGS.length,
        customInstructions: "",
      });
      showToast("Reset to defaults", "success");
    } catch (err: unknown) {
      showErrorToast(err instanceof Error && err.message ? err.message : "Failed to reset preferences");
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="custom-instructions-title"
    >
      <div className="w-full max-w-lg bg-[#121620] border border-white/10 rounded-2xl p-6 shadow-2xl relative">
        <div className="flex items-center justify-between border-b border-white/10 pb-4 mb-5">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-primary/15 border border-primary/30 flex items-center justify-center text-primary">
              <SlidersHorizontal className="w-4 h-4" />
            </div>
            <div>
              <h2 id="custom-instructions-title" className="text-lg font-bold text-white">
                AI Preferences
              </h2>
              <p className="text-xs text-text-muted">
                Customize LYSTRA&apos;s tone, length, and formatting rules.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close AI preferences"
            className="p-1.5 rounded-lg text-text-muted hover:text-white hover:bg-white/5 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSave} className="space-y-4">
          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-text-secondary">Response Style (Tone)</label>
            <div className="grid grid-cols-3 gap-2">
              {TONE_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  disabled={isLoading}
                  onClick={() => setTone(opt.value)}
                  className={clsx(
                    "px-2.5 py-2 rounded-xl text-xs font-medium border transition-colors",
                    tone === opt.value
                      ? "bg-primary/20 text-primary border-primary/40"
                      : "bg-black/40 text-text-secondary border-white/10 hover:bg-white/5"
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-text-secondary">Response Length</label>
            <div className="grid grid-cols-3 gap-2">
              {LENGTH_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  disabled={isLoading}
                  onClick={() => setLength(opt.value)}
                  className={clsx(
                    "px-2.5 py-2 rounded-xl text-xs font-medium border transition-colors",
                    length === opt.value
                      ? "bg-primary/20 text-primary border-primary/40"
                      : "bg-black/40 text-text-secondary border-white/10 hover:bg-white/5"
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="ci-text" className="block text-xs font-medium text-text-secondary">
                Custom Instructions
              </label>
              <span className="text-[11px] font-mono text-text-muted">
                {customInstructions.length} / 500
              </span>
            </div>
            <textarea
              id="ci-text"
              rows={4}
              maxLength={500}
              value={customInstructions}
              onChange={(e) => setCustomInstructions(e.target.value.slice(0, 500))}
              disabled={isLoading}
              placeholder='e.g. "Always answer in concise bullet points."'
              className="w-full bg-black/40 border border-white/10 rounded-xl px-3 py-2.5 text-sm text-white placeholder:text-text-muted/50 focus:outline-none focus:border-primary/50 resize-none"
            />
          </div>

          <div className="flex items-center justify-between pt-2 border-t border-white/10">
            <button
              type="button"
              onClick={handleClear}
              disabled={isSaving || !isAuthenticated}
              className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium text-text-secondary hover:text-error hover:bg-error/10 border border-white/10 hover:border-error/20 transition-colors disabled:opacity-40"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Reset to Defaults
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-xl text-xs font-medium text-text-secondary hover:text-white hover:bg-white/5 transition-colors"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={!isDirty || isSaving || isLoading}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-medium bg-primary hover:bg-primary/90 text-white transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <Save className="w-3.5 h-3.5" />
                {isSaving ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
