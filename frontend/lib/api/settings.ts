import { ApiClient } from "./client";

export interface UserSettingsData {
  default_model: string;
  temperature: number;
  personality: string;
  response_style: string;
  language: string;
  proactivity_level: string;
  verbosity: number;
  expertise_level: string;
  preferred_length: string;
  tone: string;
  default_location?: string;
  custom_instructions: string;
}

export const DEFAULT_USER_SETTINGS: UserSettingsData = {
  default_model: "qwen3:4b",
  temperature: 0.4,
  personality: "executive",
  response_style: "balanced",
  language: "en",
  proactivity_level: "medium",
  verbosity: 2,
  expertise_level: "general",
  preferred_length: "balanced",
  tone: "executive",
  default_location: "",
  custom_instructions: "",
};

export const settingsClient = {
  get: () => ApiClient.get<{ settings: UserSettingsData }>("/api/v1/settings"),
  update: (updates: Partial<UserSettingsData>) =>
    ApiClient.post<{ settings: UserSettingsData }>("/api/v1/settings", updates),
  clearPreferences: () =>
    ApiClient.delete<{ status: string; deleted_preferences?: number }>("/api/v1/privacy/preferences"),
  deleteChatHistory: () =>
    ApiClient.delete<{ status: string; deleted_conversations?: number }>("/api/v1/privacy/conversations"),
  deleteAccount: () =>
    ApiClient.delete<{ status: string; message?: string }>("/api/v1/privacy/account"),
};
