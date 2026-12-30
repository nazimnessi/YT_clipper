import { useAuth } from '../auth/AuthContext';
import { FullPageLoader } from '../components/FullPageLoader';

export function JobsPage() {
  const { user, loading } = useAuth();

  if (loading) {
    return <FullPageLoader />;
  }

  return (
    <div className="space-y-1.5">
      <h1 className="text-2xl font-semibold tracking-tight">Jobs</h1>
      <p className="text-sm text-muted-foreground">
        Signed in as{' '}
        <span className="font-medium text-foreground">
          {user?.email ?? 'unknown'}
        </span>
      </p>

      <div className="mt-8 flex min-h-72 flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card/40 px-6 text-center">
        <p className="font-medium text-foreground">No jobs yet</p>
        <p className="max-w-sm text-sm leading-relaxed text-muted-foreground">
          Clip automation jobs will appear here. This page is a placeholder —
          job creation and monitoring are coming in the next phase.
        </p>
      </div>
    </div>
  );
}
