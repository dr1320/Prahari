import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const apiFetchMock = vi.fn();
vi.mock('@/lib/api', () => ({
  apiFetch: (...args: unknown[]) => apiFetchMock(...args),
}));

vi.mock('react-hot-toast', () => ({
  default: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

import { ShiftsView } from './ShiftsView';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ShiftsView', () => {
  beforeEach(() => {
    apiFetchMock.mockReset();
  });

  it('lets the user create a shift from the empty state without pointing to Settings', async () => {
    apiFetchMock
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        jsonResponse(
          {
            id: 'shift-1',
            name: 'Day Shift',
            timezone: 'Asia/Kolkata',
            start_minute: 480,
            end_minute: 960,
            weekdays: [1, 2, 3, 4, 5],
            enabled: true,
          },
          201,
        ),
      );

    render(<ShiftsView />);

    expect(await screen.findByText('No shifts defined')).toBeInTheDocument();
    expect(screen.queryByText(/Settings → Operating model/i)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Add shift' }));

    fireEvent.change(screen.getByLabelText('Shift name'), { target: { value: 'Day Shift' } });
    fireEvent.change(screen.getByLabelText('Timezone'), { target: { value: 'Asia/Kolkata' } });
    fireEvent.change(screen.getByLabelText('Start time'), { target: { value: '08:00' } });
    fireEvent.change(screen.getByLabelText('End time'), { target: { value: '16:00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sat' }));
    fireEvent.click(screen.getByRole('button', { name: 'Sun' }));
    fireEvent.click(screen.getByRole('button', { name: 'Create shift' }));

    await waitFor(() => {
      expect(apiFetchMock).toHaveBeenCalledWith('/api/v1/operating-model/shifts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: 'Day Shift',
          timezone: 'Asia/Kolkata',
          start_minute: 480,
          end_minute: 960,
          weekdays: [1, 2, 3, 4, 5],
          enabled: true,
        }),
      });
    });

    expect(await screen.findByText('Day Shift')).toBeInTheDocument();
    expect(screen.getByText('08:00–16:00 · Asia/Kolkata')).toBeInTheDocument();
    expect(screen.getByText('Mon–Fri')).toBeInTheDocument();
  });

  it('lets the user edit an existing shift via PATCH', async () => {
    const existing = {
      id: 'shift-1',
      name: 'Day Shift',
      timezone: 'UTC',
      start_minute: 480,
      end_minute: 960,
      weekdays: [1, 2, 3, 4, 5, 6, 7],
      enabled: true,
    };

    apiFetchMock
      .mockResolvedValueOnce(jsonResponse([existing]))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        jsonResponse({
          ...existing,
          timezone: 'Asia/Kolkata',
          end_minute: 1020,
          enabled: false,
        }),
      );

    render(<ShiftsView />);

    expect(await screen.findByText('Day Shift')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));

    fireEvent.change(screen.getByLabelText('Timezone'), { target: { value: 'Asia/Kolkata' } });
    fireEvent.change(screen.getByLabelText('End time'), { target: { value: '17:00' } });
    fireEvent.click(screen.getByLabelText('Enabled'));
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() => {
      expect(apiFetchMock).toHaveBeenCalledWith('/api/v1/operating-model/shifts/shift-1', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: 'Day Shift',
          timezone: 'Asia/Kolkata',
          start_minute: 480,
          end_minute: 1020,
          weekdays: [1, 2, 3, 4, 5, 6, 7],
          enabled: false,
        }),
      });
    });

    expect(await screen.findByText('08:00–17:00 · Asia/Kolkata')).toBeInTheDocument();
    expect(screen.getByText('disabled')).toBeInTheDocument();
  });

  it('refuses a shift that covers no time', async () => {
    apiFetchMock.mockResolvedValueOnce(jsonResponse([])).mockResolvedValueOnce(jsonResponse([]));
    render(<ShiftsView />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add shift' }));
    fireEvent.change(screen.getByLabelText('Shift name'), { target: { value: 'Night' } });
    fireEvent.change(screen.getByLabelText('End time'), { target: { value: '08:00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create shift' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('starts and ends at the same time');
    expect(apiFetchMock).toHaveBeenCalledTimes(2);
  });
});
