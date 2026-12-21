'use client';

import { type ComponentProps, useState } from 'react';
import { ImageOffIcon } from 'lucide-react';
import { getMe } from '@/lib/api/auth';
import { removedNoteAt } from '@/lib/run-files';
import { cn } from '@/lib/utils';

/**
 * An image from a FastAPI route that needs the login cookie. An <img> cannot
 * refresh the login, so the first failure asks `/auth/me` through the client
 * (which refreshes), then loads once more (spec 0014, *Keeping media working*).
 * A second failure says why the image is gone when it was removed (spec 0026, AC-16).
 */
export function GuardedImage({ src, alt, className, missing = 'Not available', ...props }: ComponentProps<'img'> & {
  src: string;
  alt: string;
  missing?: string;
}) {
  const [tries, setTries] = useState(0);
  const [removed, setRemoved] = useState<string | null>(null);
  if (tries > 1) {
    return (
      <span className={cn('flex min-h-24 flex-col items-center justify-center gap-2 rounded-md border border-dashed p-4 text-center text-xs text-muted-foreground', className)}>
        <ImageOffIcon aria-hidden className="size-5" />
        {removed ?? missing}
      </span>
    );
  }
  const retry = async () => {
    if (tries === 0) await getMe().catch(() => undefined);
    else setRemoved(await removedNoteAt(src));
    setTries((count) => count + 1);
  };
  return (
    // A plain <img>: the route needs the cookie, not the image optimizer.
    <img
      {...props}
      key={tries}
      src={tries ? `${src}${src.includes('?') ? '&' : '?'}retry=${tries}` : src}
      alt={alt}
      className={className}
      onError={() => void retry()}
    />
  );
}
