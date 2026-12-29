import * as React from 'react';
import { BADGE_TONE_CLASSES, type BadgeTone } from '@/lib/status';
import { cn } from '@/lib/utils';

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
}

export function Badge({ className, tone = 'slate', ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap',
        BADGE_TONE_CLASSES[tone],
        className
      )}
      {...props}
    />
  );
}
