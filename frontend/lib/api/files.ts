import { fetchApi } from "./client";

export const filesClient = {
  upload: (formData: FormData, signal?: AbortSignal) => fetchApi("/api/v1/files/upload", {
    method: "POST",
    body: formData,
    signal,
  }),
  remove: (fileId: string) => fetchApi(`/api/v1/files/${fileId}`, {
    method: "DELETE",
  }),
};
