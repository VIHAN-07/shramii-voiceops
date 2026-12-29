import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from '@/pages/Dashboard';
import TestLab from '@/pages/TestLab';

describe('Dashboard and TestLab states', () => {
  it('shows error banner on Dashboard when backend metrics fail', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new Error('Connection refused'))
    );

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeInTheDocument();
    });
    expect(screen.getByText(/Cannot reach backend API/i)).toBeInTheDocument();
  });

  it('shows empty state in TestLab when API returns zero cases', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => [],
      })
    );

    render(
      <MemoryRouter>
        <TestLab />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('No test cases returned')).toBeInTheDocument();
    });
    expect(screen.getByText(/Isolated Fixture Execution/i)).toBeInTheDocument();
  });

  it('renders Dashboard KPIs from live API response without hardcoded metrics', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => ({
          tomorrow_date: '2026-12-30',
          total_scheduled: 10,
          confirmed: 4,
          cancelled: 1,
          pending: 2,
          available_slots: 3,
          waiting_list: 4,
          human_review: 2,
          do_not_call: 1,
          technician_utilization: [],
          call_outcomes: [],
          recent_activity: [],
        }),
      })
    );

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Total Scheduled')).toBeInTheDocument();
    });
    expect(screen.getByText('10')).toBeInTheDocument();
    expect(screen.getByText('No call outcomes yet')).toBeInTheDocument();
  });
});
