import * as React from 'react';
import { Check, Copy } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn, copyToClipboard } from '@/lib/utils';

interface JsonViewerProps {
  data: unknown;
  title?: string;
  maxHeightClass?: string;
  className?: string;
  emptyText?: string;
}

export function JsonViewer({
  data,
  title,
  maxHeightClass = 'max-h-72',
  className,
  emptyText = 'No structured payload recorded yet.',
}: JsonViewerProps) {
  const [copied, setCopied] = React.useState(false);

  const formatted = React.useMemo(() => {
    if (data === null || data === undefined) return '';
    if (typeof data === 'string') return data;
    try {
      return JSON.stringify(data, null, 2);
    } catch {
      return String(data);
    }
  }, [data]);

  const handleCopy = async () => {
    if (!formatted) return;
    const ok = await copyToClipboard(formatted);
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  };

  return (
    <div className={cn('rounded-lg border border-slate-200 bg-slate-950 text-slate-100 overflow-hidden', className)}>
      {(title || formatted) && (
        <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-3 py-1.5">
          <span className="text-[11px] font-medium text-slate-300 font-mono">{title || 'JSON'}</span>
          {formatted && (
            <Button
              variant="ghost"
              size="xs"
              onClick={handleCopy}
              className="h-6 px-2 text-[11px] text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
              {copied ? 'Copied' : 'Copy'}
            </Button>
          )}
        </div>
      )}
      {formatted ? (
        <pre
          className={cn(
            'overflow-auto p-3 text-[11px] leading-relaxed font-mono text-slate-100',
            maxHeightClass
          )}
        >
          <code>{formatted}</code>
        </pre>
      ) : (
        <div className="px-3 py-5 text-center text-xs text-slate-400">{emptyText}</div>
      )}
    </div>
  );
}
