import { ChangePasswordView } from '@/components/settings/ChangePasswordView';

export const metadata = {
  title: 'Change Password',
};

export default function ChangePasswordPage() {
  return (
    <div className="p-6">
      <ChangePasswordView />
    </div>
  );
}
