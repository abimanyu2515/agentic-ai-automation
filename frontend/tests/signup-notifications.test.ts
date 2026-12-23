import { describe, expect, test, vi } from 'vitest';
import { publishSignupNotification, subscribeSignupNotifications } from '../lib/server/signup-notifications';

describe('sign up notification hub', () => {
  test('publishes only the applicant name, email, and time', () => {
    const received: unknown[] = [];
    const stop = subscribeSignupNotifications((notification) => received.push(notification));
    try {
      const createdAt = new Date('2026-12-23T12:00:00Z');
      publishSignupNotification({ name: 'Pat', email: 'pat@example.com', createdAt });
      expect(received).toHaveLength(1);
      const notification = received[0] as Record<string, unknown>;
      expect(notification).toMatchObject({ name: 'Pat', email: 'pat@example.com', createdAt: createdAt.toISOString() });
      expect(Object.keys(notification).sort()).toEqual(['createdAt', 'email', 'id', 'name']);
      expect(typeof notification.id).toBe('string');
    } finally {
      stop();
    }
  });

  test('unsubscribes a listener and keeps delivering when another throws', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const good = vi.fn();
    const stopBad = subscribeSignupNotifications(() => {
      throw new Error('listener failed');
    });
    const stopGood = subscribeSignupNotifications(good);
    try {
      publishSignupNotification({ name: null, email: 'pat@example.com' });
      expect(good).toHaveBeenCalledTimes(1);
      expect(good.mock.calls[0][0].name).toBeNull();
      expect(error).toHaveBeenCalledTimes(1);
      stopGood();
      publishSignupNotification({ name: 'Second', email: 'second@example.com' });
      expect(good).toHaveBeenCalledTimes(1);
    } finally {
      stopBad();
      stopGood();
      error.mockRestore();
    }
  });

  test('clears the listener once it is unsubscribed', () => {
    const listener = vi.fn();
    const stop = subscribeSignupNotifications(listener);
    stop();
    publishSignupNotification({ email: 'pat@example.com' });
    expect(listener).not.toHaveBeenCalled();
  });
});
