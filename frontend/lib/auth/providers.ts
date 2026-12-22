// Server side only (spec 0027). Which OAuth providers have their keys set.
export type SocialProvider = 'google' | 'github';

export function socialProviderConfig(): Partial<Record<SocialProvider, { clientId: string; clientSecret: string }>> {
  const config: Partial<Record<SocialProvider, { clientId: string; clientSecret: string }>> = {};
  if (process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET) {
    config.google = { clientId: process.env.GOOGLE_CLIENT_ID, clientSecret: process.env.GOOGLE_CLIENT_SECRET };
  }
  if (process.env.GITHUB_CLIENT_ID && process.env.GITHUB_CLIENT_SECRET) {
    config.github = { clientId: process.env.GITHUB_CLIENT_ID, clientSecret: process.env.GITHUB_CLIENT_SECRET };
  }
  return config;
}

export const enabledSocialProviders = () => Object.keys(socialProviderConfig()) as SocialProvider[];
