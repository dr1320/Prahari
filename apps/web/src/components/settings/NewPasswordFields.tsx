/** The floor `services/api/app/services/local_passwords.py` enforces. */
export const MIN_PASSWORD_LENGTH = 12;

export function newPasswordProblem(next: string, repeat: string): string | null {
  if (next.length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  if (next !== repeat) return 'The two new passwords are not the same.';
  return null;
}

interface Props {
  next: string;
  repeat: string;
  onNext: (value: string) => void;
  onRepeat: (value: string) => void;
  disabled?: boolean;
}

const INPUT =
  'w-full rounded border border-gray-700 bg-surface-card px-3.5 py-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none disabled:opacity-60';

export function NewPasswordFields({ next, repeat, onNext, onRepeat, disabled }: Props) {
  return (
    <>
      <label className="block">
        <span className="mb-1.5 block text-sm font-medium text-fg-secondary">New password</span>
        <input
          type="password"
          autoComplete="new-password"
          aria-describedby="new-password-hint"
          value={next}
          onChange={(e) => onNext(e.target.value)}
          disabled={disabled}
          required
          className={INPUT}
        />
        <span id="new-password-hint" className="mt-1 block text-xs text-fg-subtle">
          At least {MIN_PASSWORD_LENGTH} characters. A few unrelated words work well.
        </span>
      </label>
      <label className="block">
        <span className="mb-1.5 block text-sm font-medium text-fg-secondary">Repeat the new password</span>
        <input
          type="password"
          autoComplete="new-password"
          value={repeat}
          onChange={(e) => onRepeat(e.target.value)}
          disabled={disabled}
          required
          className={INPUT}
        />
      </label>
    </>
  );
}
