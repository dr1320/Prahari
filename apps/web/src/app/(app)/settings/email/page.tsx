import { EmailSettingsView } from '@/components/settings/EmailSettingsView';

export const metadata = {
  title: 'Email',
};

export default function EmailSettingsPage() {
  return (
    <div className="p-6">
      <div className="mb-4">
        <h2 className="text-xl font-bold text-gray-100">Email</h2>
        <p className="mt-0.5 text-sm text-gray-500">Send alerts, approvals and reports through your own mail server.</p>
      </div>
      <EmailSettingsView />
    </div>
  );
}
