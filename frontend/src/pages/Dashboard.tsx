import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Button } from "../components/common/Button";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { RecentConversations } from "../components/dashboard/RecentConversations";
import { RecentDocuments } from "../components/dashboard/RecentDocuments";
import { StatsOverview } from "../components/dashboard/StatsOverview";
import { WelcomeSection } from "../components/dashboard/WelcomeSection";
import { useAuth } from "../hooks/useAuth";
import { useConversations } from "../hooks/useConversations";
import { useDocuments } from "../hooks/useDocuments";
import { fetchHealth } from "../services/api";
import type { HealthResponse } from "../types/health";

export function DashboardPage() {
  const { user } = useAuth();
  const {
    documents,
    loading: docsLoading,
    error: docsError,
    refresh: refreshDocs,
  } = useDocuments();
  const {
    conversations,
    loading: convsLoading,
    error: convsError,
    refresh: refreshConvs,
  } = useConversations();

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthError, setHealthError] = useState<string | null>(null);

  const loadHealth = useCallback(async () => {
    setHealthLoading(true);
    setHealthError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch (err) {
      setHealth(null);
      setHealthError(
        err instanceof Error ? err.message : "Backend health check failed"
      );
    } finally {
      setHealthLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadHealth();
  }, [loadHealth]);

  async function handleRefreshAll() {
    await Promise.all([refreshDocs(), refreshConvs(), loadHealth()]);
  }

  const combinedError = docsError || convsError || healthError;
  const isStatsLoading = docsLoading || convsLoading || healthLoading;

  return (
    <div>
      <WelcomeSection userName={user?.name ?? "User"} />

      <div
        style={{
          display: "flex",
          justifyContent: "flex-end",
          marginBottom: "16px",
        }}
      >
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void handleRefreshAll()}
          disabled={isStatsLoading}
        >
          <RefreshCw size={14} aria-hidden="true" />
          Refresh Dashboard
        </Button>
      </div>

      <ErrorMessage message={combinedError} />

      <StatsOverview
        documentCount={documents.length}
        conversationCount={conversations.length}
        health={health}
        loading={isStatsLoading}
      />

      <div className="dashboard-columns">
        <RecentDocuments documents={documents} loading={docsLoading} />
        <RecentConversations
          conversations={conversations}
          loading={convsLoading}
        />
      </div>
    </div>
  );
}
