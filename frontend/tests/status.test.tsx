import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { getStatusMeta } from '@/lib/status';
import { formatAppliance, safeExternalUrl } from '@/lib/utils';

describe('status metadata and StatusBadge', () => {
  it('maps core VoiceOps statuses to semantic tones', () => {
    expect(getStatusMeta('confirmed').tone).toBe('emerald');
    expect(getStatusMeta('cancelled').tone).toBe('rose');
    expect(getStatusMeta('safety_escalated').tone).toBe('rose');
    expect(getStatusMeta('human_review').tone).toBe('amber');
    expect(getStatusMeta('dnc_paused').tone).toBe('violet');
    expect(getStatusMeta('rescheduled').tone).toBe('sky');
    expect(getStatusMeta('partial_fee_only_unknown_repair_cost').label).toBe('Partial · Fee Only');
  });

  it('renders StatusBadge with accessible readable text', () => {
    render(<StatusBadge status="interrupted_human_review" />);
    expect(screen.getByText('Paused · Human Review')).toBeInTheDocument();
  });

  it('formats appliance names and validates external URLs safely', () => {
    expect(formatAppliance('ro_purifier')).toBe('RO Purifier');
    expect(formatAppliance('washing_machine')).toBe('Washing Machine');
    expect(safeExternalUrl('https://smith.langchain.com/o/abc/projects/p/xyz')).toContain('smith.langchain.com');
    expect(safeExternalUrl('javascript:alert(1)')).toBeNull();
  });
});
