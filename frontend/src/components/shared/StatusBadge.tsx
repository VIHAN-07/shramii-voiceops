import { Badge } from '@/components/ui/badge';
import { getStatusMeta } from '@/lib/status';

interface StatusBadgeProps {
  status: string | null | undefined;
  labelOverride?: string;
  className?: string;
}

export function StatusBadge({ status, labelOverride, className }: StatusBadgeProps) {
  const meta = getStatusMeta(status);
  return (
    <Badge tone={meta.tone} className={className}>
      {labelOverride ?? meta.label}
    </Badge>
  );
}
