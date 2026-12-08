import { api } from './client';

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
}

export interface Me extends User {
  /** Every "Module.action" of the user's role. */
  permissions: string[];
  /** Whether the chat assistant is on (spec 0005). Every role learns it here. */
  chat_enabled?: boolean;
}

export const getMe = () => api<Me>('/api/v1/auth/me');

// The answer also holds tokens, for Bearer clients. They are never read here.
export const login = (email: string, password: string) =>
  api<{ user: User }>('/api/v1/auth/login', { method: 'POST', json: { email, password } });

export const logout = () => api('/api/v1/auth/logout', { method: 'POST' });

/** Refused with the reason when the user may not do `permission` ("Module.action") in the project. */
export function authorize(projectId: string, permission: string) {
  const [module, action] = permission.split('.');
  return api<{ project_id: string }>(
    `/api/v1/auth/authorize?${new URLSearchParams({ module, action, project_id: projectId })}`,
  );
}
