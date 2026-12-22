import { fetchApi } from "./client";
import { Memory, MemoryCreatePayload, MemoryUpdatePayload } from "../../types/memory";

export const memoryClient = {
  list: (filter?: string) =>
    fetchApi<Memory[]>(
      `/api/v1/memory${filter ? `?memory_type=${encodeURIComponent(filter)}` : ""}`
    ),
  create: (payload: MemoryCreatePayload) =>
    fetchApi<Memory>("/api/v1/memory", {
      method: "POST",
      body: JSON.stringify({ source: "manual", ...payload }),
    }),
  update: (id: string, payload: MemoryUpdatePayload) =>
    fetchApi<Memory>(`/api/v1/memory/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  search: (query: string, limit = 10) =>
    fetchApi<Memory[]>("/api/v1/memory/search", {
      method: "POST",
      body: JSON.stringify({ query, limit }),
    }),
  delete: (id: string) =>
    fetchApi(`/api/v1/memory/${encodeURIComponent(id)}`, { method: "DELETE" }),
};
