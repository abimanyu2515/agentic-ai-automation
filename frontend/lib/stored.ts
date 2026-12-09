import { useCallback, useSyncExternalStore } from 'react';

// Small hints the browser remembers (spec 0014, *Browser storage*). Never a
// source of truth: what they name is checked against FastAPI.

export const LAST_PROJECT = 'last_project_id';
export const SIDEBAR_COLLAPSED = 'sidebar_collapsed';

const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

export function readStored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // storage is turned off
  }
}

export function writeStored(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // storage is turned off, and the hint is lost on the next load
  }
  listeners.forEach((listener) => listener());
}

export function useStored(key: string): [string | null, (value: string | null) => void] {
  const value = useSyncExternalStore(subscribe, () => readStored(key), () => null);
  return [value, useCallback((next) => writeStored(key, next), [key])];
}
