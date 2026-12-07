import { LogOut } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Button } from "../components/common/Button";
import { useAuth } from "../hooks/useAuth";
import { formatDateTime } from "../utils/formatters";

export function SettingsPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  if (!user) {
    return null;
  }

  function handleLogout() {
    logout();
    navigate("/login", { replace: true });
  }

  return (
    <div>
      <div className="eyebrow">Account</div>
      <h1 className="page-heading">Settings</h1>
      <p className="page-lead">
        View your authenticated account profile and manage your active session.
      </p>

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">User Profile</h2>
          <Button variant="primary" onClick={handleLogout}>
            <LogOut size={15} aria-hidden="true" />
            Log Out
          </Button>
        </div>

        <div className="stats-grid" style={{ marginBottom: 0 }}>
          <div className="stat-card">
            <div className="stat-label">Name</div>
            <div className="stat-value" style={{ fontSize: "1.05rem" }}>
              {user.name}
            </div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Email</div>
            <div className="stat-value" style={{ fontSize: "1.05rem" }}>
              {user.email}
            </div>
          </div>
          <div className="stat-card">
            <div className="stat-label">User ID</div>
            <div className="mono-meta" style={{ wordBreak: "break-all" }}>
              {user.id}
            </div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Member Since</div>
            <div className="stat-value" style={{ fontSize: "1rem" }}>
              {formatDateTime(user.created_at)}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
