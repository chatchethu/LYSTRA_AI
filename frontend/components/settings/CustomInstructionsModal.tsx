"use client";

import React, { useEffect, useState } from "react";
import { SlidersHorizontal, X, Trash2, Save } from "lucide-react";
import { DEFAULT_USER_SETTINGS, settingsClient } from "@/lib/api/settings";
import { useAuth } from "@/components/auth/AuthProvider";
import { useToast } from "@/components/ui/ToastContext";

interface CustomInstructionsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export function CustomInstructionsModal({ isOpen, onClose }: CustomInstructionsModalProps) {
  const { isAuthenticated } = useAuth();
  const { showToast, showErrorToast } = useToast();

  const [expertiseLevel, setExpertiseLevel] = useState(DEFAULT_USER_SETTINGS.expertise_level);
  const [preferredLength, setPreferredLength] = useState(DEFAULT_USER_SETTINGS.preferred_length);
  const [tone, setTone] = useState(DEFAULT_USER_SETTINGS.tone);
  const [customInstructions, setCustomInstructions] = useState("");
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
        setExpertiseLevel(res.settings.expertise_level || "general");
        setPreferredLength(res.settings.preferred_length || "balanced");
        setTone(res.settings.tone || "executive");
        setCustomInstructions(res.settings.custom_instructions || "");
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

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAuthenticated) {
      window.dispatchEvent(new Event("show-auth-modal"));
      onClose();
      return;
    }
    setIsSaving(true);
    try {
      await settingsClient.update({
        expertise_level: expertiseLevel,
        preferred_length: preferredLength,
        tone,
        custom_instructions: customInstructions.trim(),
      });
      showToast("Custom instructions saved", "success");
      onClose();
    } catch (err: unknown) {
      showErrorToast(err instanceof Error && err.message ? err.message : "Failed to save custom instructions");
    } finally {
      setIsSaving(false);
    }
  };

  const handleClear = async () => {
    if (!isAuthenticated) return;
    setIsSaving(true);
    try {
      await settingsClient.clearPreferences();
      setExpertiseLevel(DEFAULT_USER_SETTINGS.expertise_level);
      setPreferredLength(DEFAULT_USER_SETTINGS.preferred_length);
      setTone(DEFAULT_USER_SETTINGS.tone);
      setCustomInstructions("");
      showToast("Preferences cleared", "success");
    } catch (err: unknown) {
      showErrorToast(err instanceof Error && err.message ? err.message : "Failed to clear preferences");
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
                Custom Instructions
              </h2>
              <p className="text-xs text-text-muted">
                Personalize how LYSTRA tailors responses to your role and style.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close custom instructions"
            className="p-1.5 rounded-lg text-text-muted hover:text-white hover:bg-white/5 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label htmlFor="ci-expertise" className="block text-xs font-medium text-text-secondary">
                Role / Expertise Level
              </label>
              <select
                id="ci-expertise"
                value={expertiseLevel}
                onChange={(e) => setExpertiseLevel(e.target.value)}
                disabled={isLoading}
                className="w-full bg-black/40 border border-white/10 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-primary/50"
              >
                <option value="general">General Professional</option>
                <option value="beginner">Beginner</option>
                <option value="software_engineer">Software Engineer</option>
                <option value="business_executive">Business Executive</option>
                <option value="data_analyst">Data Analyst</option>
                <option value="researcher">Researcher / Student</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="ci-length" className="block text-xs font-medium text-text-secondary">
                Preferred Response Length
              </label>
              <select
                id="ci-length"
                value={preferredLength}
                onChange={(e) => setPreferredLength(e.target.value)}
                disabled={isLoading}
                className="w-full bg-black/40 border border-white/10 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-primary/50"
              >
                <option value="concise">Concise / TL;DR</option>
                <option value="balanced">Balanced</option>
                <option value="detailed">Detailed</option>
              </select>
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="ci-tone" className="block text-xs font-medium text-text-secondary">
              Response Tone
            </label>
            <select
              id="ci-tone"
              value={tone}
              onChange={(e) => setTone(e.target.value)}
              disabled={isLoading}
              className="w-full bg-black/40 border border-white/10 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-primary/50"
            >
              <option value="executive">Executive &amp; Polished</option>
              <option value="formal">Formal</option>
              <option value="direct">Direct &amp; Crisp</option>
              <option value="analytical">Analytical</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="ci-text" className="block text-xs font-medium text-text-secondary">
              Personal Background &amp; Custom Rules
            </label>
            <textarea
              id="ci-text"
              rows={4}
              maxLength={2000}
              value={customInstructions}
              onChange={(e) => setCustomInstructions(e.target.value)}
              disabled={isLoading}
              placeholder='e.g. "I am a Business Executive. Focus on ROI and strategic impact, avoid deep technical jargon, or always provide Python examples."'
              className="w-full bg-black/40 border border-white/10 rounded-xl px-3 py-2.5 text-sm text-white placeholder:text-text-muted/50 focus:outline-none focus:border-primary/50 resize-none"
            />
            <p className="text-[11px] text-text-muted">
              Stored solely to personalize your AI responses. You can clear preferences anytime.
            </p>
          </div>

          <div className="flex items-center justify-between pt-2 border-t border-white/10">
            <button
              type="button"
              onClick={handleClear}
              disabled={isSaving || !isAuthenticated}
              className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium text-error hover:bg-error/10 border border-error/20 transition-colors disabled:opacity-40"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Clear Preferences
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
                disabled={isSaving || isLoading}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-medium bg-primary hover:bg-primary/90 text-white transition-colors disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                {isSaving ? "Saving..." : "Save"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
