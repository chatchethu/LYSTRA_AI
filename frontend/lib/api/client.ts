// frontend/lib/api/client.ts
// Authentication is handled entirely via HttpOnly cookies set by the backend on login.
// The frontend never touches the token directly — it simply sends credentials: 'include'
// on every request so the browser forwards the cookie automatically.

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || '').replace(/\/$/, '')

export const getApiUrl = () => API_BASE

let _refreshPromise: Promise<boolean> | null = null;

/** Ask the backend to refresh the access_token cookie using the refresh_token cookie */
export const tryRefreshToken = (): Promise<boolean> => {
  if (_refreshPromise) return _refreshPromise;

  _refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
      });
      return res.ok;
    } catch {
      return false;
    } finally {
      _refreshPromise = null;
    }
  })();

  return _refreshPromise;
};

export const PUBLIC_AUTH_PATHS = new Set(['/login', '/register', '/privacy', '/terms']);

export const isPublicAuthPath = (pathname?: string): boolean => {
  const path = pathname ?? (typeof window !== 'undefined' ? window.location.pathname : '');
  return PUBLIC_AUTH_PATHS.has(path);
};

const clearSessionAndRedirect = () => {
  if (typeof window !== 'undefined' && !isPublicAuthPath(window.location.pathname)) {
    // Hard redirect is required on expired sessions outside React (no router/redirect() available here).
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = '/login';
  }
};

export interface NormalizedApiError extends Error {
  code: string;
  status: number;
  requestId: string;
  isNormalized: true;
}

interface ErrorDetailItem {
  msg?: string;
}

interface ApiErrorResponse {
  detail?: string | ErrorDetailItem[];
  message?: string | ErrorDetailItem[];
  code?: string;
  requestId?: string;
}

function createNormalizedError(
  message: string,
  code: string,
  status: number,
  requestId: string
): NormalizedApiError {
  const error = new Error(message) as NormalizedApiError;
  error.code = code;
  error.status = status;
  error.requestId = requestId;
  error.isNormalized = true;
  return error;
}

export class ApiClient {
  static async request<T>(
    endpoint: string,
    options: RequestInit = {},
    _isRetry = false
  ): Promise<T> {
    const url = endpoint.startsWith('http') ? endpoint : `${API_BASE}${endpoint}`;

    const headers = new Headers(options.headers || {});
    if (!headers.has('Content-Type') && !(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json');
    }

    let response: Response;
    try {
      response = await fetch(url, {
        ...options,
        headers,
        credentials: 'include', // Always send HttpOnly cookies
      });
    } catch {
      throw createNormalizedError(
        'Network error. The server is unreachable.',
        'NETWORK_ERROR',
        0,
        'unknown'
      );
    }

    const isAuthEndpoint =
      endpoint.includes('/auth/login') ||
      endpoint.includes('/auth/register') ||
      endpoint.includes('/auth/refresh') ||
      endpoint.includes('/auth/logout');
    if (response.status === 401 && !_isRetry && !isAuthEndpoint) {
      const refreshed = await tryRefreshToken();
      if (refreshed) {
        return ApiClient.request<T>(endpoint, options, true);
      }
      clearSessionAndRedirect();
      throw createNormalizedError(
        'Unauthorized',
        'AUTH_ERROR',
        401,
        response.headers.get('x-request-id') || 'unknown'
      );
    }

    if (!response.ok) {
      let errDetail = 'API Error';
      let errCode = 'SERVER_ERROR';
      let requestId = response.headers.get('x-request-id') || 'unknown';
      
      try {
        const errorData = (await response.json()) as ApiErrorResponse;
        const rawDetail = errorData.detail ?? errorData.message;
        if (Array.isArray(rawDetail)) {
          errDetail = rawDetail.map((d) => d?.msg || JSON.stringify(d)).join(', ');
        } else if (typeof rawDetail === 'string' && rawDetail) {
          errDetail = rawDetail;
        }
        errCode = errorData.code || (response.status === 429 ? 'RATE_LIMITED' : response.status === 403 ? 'FORBIDDEN' : 'SERVER_ERROR');
        requestId = errorData.requestId || requestId;
      } catch {}
      
      throw createNormalizedError(errDetail, errCode, response.status, requestId);
    }

    if (response.status === 204) {
      return {} as T;
    }

    return response.json();
  }

  static get<T>(endpoint: string, options?: RequestInit) {
    return this.request<T>(endpoint, { ...options, method: 'GET' });
  }

  private static serializeBody(body: unknown): BodyInit | undefined {
    if (body === undefined || body === null) return undefined;
    if (body instanceof FormData || typeof body === 'string') return body;
    return JSON.stringify(body);
  }

  static post<T>(endpoint: string, body?: unknown, options?: RequestInit) {
    return this.request<T>(endpoint, {
      ...options,
      method: 'POST',
      body: this.serializeBody(body),
    });
  }

  static put<T>(endpoint: string, body: unknown, options?: RequestInit) {
    return this.request<T>(endpoint, {
      ...options,
      method: 'PUT',
      body: this.serializeBody(body),
    });
  }

  static delete<T>(endpoint: string, options?: RequestInit) {
    return this.request<T>(endpoint, { ...options, method: 'DELETE' });
  }
}

export const fetchApi = async <T>(endpoint: string, options: RequestInit = {}): Promise<T> => {
  const method = (options.method || 'GET').toUpperCase();
  if (method === 'GET') return ApiClient.get<T>(endpoint, options);
  if (method === 'POST') return ApiClient.post<T>(endpoint, options.body, options);
  if (method === 'PUT') return ApiClient.put<T>(endpoint, options.body, options);
  if (method === 'DELETE') return ApiClient.delete<T>(endpoint, options);
  return ApiClient.request<T>(endpoint, options);
};

/** @deprecated No longer reads token — kept only for compatibility */
export const getAuthToken = (): string => '';
