import type { HealthResponse } from "../../types/health";

interface StatsOverviewProps {
  documentCount: number;
  conversationCount: number;
  health: HealthResponse | null;
  loading: boolean;
}

export function StatsOverview({
  documentCount,
  conversationCount,
  health,
  loading,
}: StatsOverviewProps) {
  if (loading) {
    return (
      <div className="stats-grid" aria-label="Loading dashboard statistics">
        <div className="stat-card">
          <div className="skeleton-line" style={{ width: "60%" }} />
          <div className="skeleton-line" style={{ width: "35%", height: "28px" }} />
        </div>
        <div className="stat-card">
          <div className="skeleton-line" style={{ width: "60%" }} />
          <div className="skeleton-line" style={{ width: "35%", height: "28px" }} />
        </div>
        <div className="stat-card">
          <div className="skeleton-line" style={{ width: "60%" }} />
          <div className="skeleton-line" style={{ width: "50%", height: "28px" }} />
        </div>
      </div>
    );
  }

  return (
    <div className="stats-grid">
      <div className="stat-card">
        <div className="stat-label">Uploaded Documents</div>
        <div className="stat-value">{documentCount}</div>
      </div>
      <div className="stat-card">
        <div className="stat-label">Conversations</div>
        <div className="stat-value">{conversationCount}</div>
      </div>
      <div className="stat-card">
        <div className="stat-label">Backend &amp; Database</div>
        <div className="stat-value" style={{ fontSize: "1rem" }}>
          {health
            ? `${health.status.toUpperCase()} · DB ${health.checks.database} · ${(
                health.checks.ai_provider ?? "openai"
              ).toUpperCase()}`
            : "Unavailable"}
        </div>
      </div>
    </div>
  );
}
