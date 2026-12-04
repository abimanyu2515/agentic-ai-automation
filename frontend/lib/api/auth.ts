import { api } from './client';

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
}

export const getMe = () => api<User & { permissions: string[] }>('/api/v1/auth/me');

// The answer also holds tokens, for Bearer clients. They are never read here.
export const login = (email: string, password: string) =>
  api<{ user: User }>('/api/v1/auth/login', { method: 'POST', json: { email, password } });
