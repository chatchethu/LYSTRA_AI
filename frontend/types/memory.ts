export type MemoryTypeValue =
  | "useful_context"
  | "preference"
  | "communication_preference"
  | "ongoing_project"
  | "recurring_task"
  | "identity_other"
  | "identity_name"
  | "temporary_information";

export interface Memory {
  id: string;
  content: string;
  memory_type: string;
  created_at: string;
  updated_at?: string;
  importance?: number;
  confidence?: number;
  source?: string;
  status?: string;
  metadata?: Record<string, unknown>;
}

export interface MemoryCreatePayload {
  content: string;
  memory_type: MemoryTypeValue;
  importance: number;
  source?: string;
}

export interface MemoryUpdatePayload {
  content?: string;
  memory_type?: MemoryTypeValue;
  importance?: number;
  status?: string;
}

export const MEMORY_TYPE_OPTIONS: { value: MemoryTypeValue; label: string }[] = [
  { value: "useful_context", label: "Context" },
  { value: "preference", label: "Preference" },
  { value: "communication_preference", label: "Communication" },
  { value: "ongoing_project", label: "Project" },
  { value: "recurring_task", label: "Task" },
  { value: "identity_other", label: "Identity" },
  { value: "identity_name", label: "Name" },
  { value: "temporary_information", label: "Temporary" },
];

export const MEMORY_TYPE_LABELS: Record<string, string> = {
  useful_context: "Context",
  preference: "Preference",
  communication_preference: "Communication",
  ongoing_project: "Project",
  recurring_task: "Task",
  identity_other: "Identity",
  identity_name: "Name",
  identity: "Identity",
  temporary_information: "Temporary",
  fact: "Context",
  goal: "Goal",
  decision: "Decision",
};
