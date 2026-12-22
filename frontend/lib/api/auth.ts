import { ApiClient, fetchApi, getApiUrl } from "./client";

export interface RegisterPayload {
  username: string;
  email: string;
  password: string;
}

export const authClient = {
  login: (formData: URLSearchParams) =>
    fetch(`${getApiUrl()}/api/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: formData.toString(),
      credentials: "include", // Critical: lets browser store the HttpOnly cookies
    }).then(async (res) => {
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Login failed");
      }
      return res.json();
    }),

  register: (data: RegisterPayload) =>
    ApiClient.post("/api/v1/auth/register", data),

  me: () => fetchApi("/api/v1/auth/me"),

  logout: () =>
    fetch(`${getApiUrl()}/api/v1/auth/logout`, {
      method: "POST",
      credentials: "include",
    }),
};
