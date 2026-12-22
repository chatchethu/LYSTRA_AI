import { fetchApi } from "./client";
import { Conversation, Message } from "../../types/chat";

export const conversationsClient = {
  list: () => fetchApi<Conversation[]>("/api/v1/conversations"),
  getMessages: (id: string, signal?: AbortSignal) =>
    fetchApi<Message[]>(`/api/v1/conversations/${id}/messages`, { signal }),
  update: (id: string, data: { title?: string; is_archived?: boolean }) =>
    fetchApi<Conversation>(`/api/v1/conversations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  delete: (id: string) => fetchApi(`/api/v1/conversations/${id}`, { method: "DELETE" }),
};
