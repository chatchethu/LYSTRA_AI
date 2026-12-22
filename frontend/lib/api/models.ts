import { fetchApi } from "./client";

export interface ModelInfo {
  id?: string;
  name?: string;
  [key: string]: unknown;
}

export const modelsClient = {
  list: () => fetchApi<ModelInfo[]>("/api/v1/models")
};
