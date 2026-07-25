export type AuthState = {
  setup_required: boolean;
  authenticated: boolean;
  username?: string;
  csrf?: string;
};

let csrf = '';
export const setCsrf = (value?: string) => { csrf = value || ''; };

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set('Content-Type', 'application/json');
  if (init.method && init.method !== 'GET') headers.set('X-CSRF-Token', csrf);
  const response = await fetch(`/api/v1${path}`, {...init, headers, credentials: 'same-origin'});
  if (!response.ok) {
    const payload = await response.json().catch(() => ({detail: response.statusText}));
    throw new Error(payload.detail || 'Anfrage fehlgeschlagen');
  }
  return response.json();
}

export const post = <T,>(path: string, body?: unknown) =>
  api<T>(path, {method: 'POST', body: body === undefined ? undefined : JSON.stringify(body)});
export const put = <T,>(path: string, body: unknown) =>
  api<T>(path, {method: 'PUT', body: JSON.stringify(body)});
export const del = <T,>(path: string) => api<T>(path, {method: 'DELETE'});
