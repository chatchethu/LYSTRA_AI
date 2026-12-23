import { ApiClient } from "./client";

export type ToneOption = "concise" | "balanced" | "casual";
export type LengthOption = "short" | "standard" | "detailed";

export interface UserSettingsData {
  tone: ToneOption;
  length: LengthOption;
  custom_instructions: string;
  default_location: string;
  follow_up_suggestions: boolean;
  web_search_enabled: boolean;
  memory_auto_learn: boolean;
}

export const DEFAULT_USER_SETTINGS: UserSettingsData = {
  tone: "balanced",
  length: "standard",
  custom_instructions: "",
  default_location: "",
  follow_up_suggestions: true,
  web_search_enabled: true,
  memory_auto_learn: true,
};

export const settingsClient = {
  get: () => ApiClient.get<{ settings: UserSettingsData }>("/api/v1/settings"),
  update: (updates: Partial<UserSettingsData>) =>
    ApiClient.post<{ settings: UserSettingsData }>("/api/v1/settings", updates),
  clearPreferences: () =>
    ApiClient.delete<{ status: string; settings?: UserSettingsData }>("/api/v1/settings/preferences"),
  getPrivacySummary: () =>
    ApiClient.get<{ active_memory_vectors?: number }>("/api/v1/privacy/dashboard"),
  deleteChatHistory: () =>
    ApiClient.delete<{ status: string; deleted_conversations?: number }>("/api/v1/privacy/conversations"),
  resetMemories: () =>
    ApiClient.delete<{ status: string; deleted_memories?: number }>("/api/v1/privacy/memories"),
  deleteAccount: () =>
    ApiClient.delete<{ status: string; message?: string }>("/api/v1/privacy/account"),
};
