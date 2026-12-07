import {
  FileText,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  Plus,
  Settings,
  X,
} from "lucide-react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../../hooks/useAuth";
import type { ConversationItem } from "../../types/conversation";
import { BrandLogo } from "../common/BrandLogo";
import { Button } from "../common/Button";

interface SidebarProps {
  open: boolean;
  onClose: () => void;
  conversations: ConversationItem[];
  onCreateConversation: () => Promise<ConversationItem | null>;
}

export function Sidebar({
  open,
  onClose,
  conversations,
  onCreateConversation,
}: SidebarProps) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  async function handleNewConversation() {
    const created = await onCreateConversation();
    onClose();
    if (created) {
      navigate(`/chat/${created.id}`);
    } else {
      navigate("/chat");
    }
  }

  function handleLogout() {
    onClose();
    logout();
    navigate("/login");
  }

  return (
    <>
      <div
        className={`sidebar-backdrop ${open ? "open" : ""}`}
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Primary sidebar">
        <div className="sidebar-brand">
          <Link to="/dashboard" className="brand-link" onClick={onClose}>
            <BrandLogo size={22} />
            <span>IntelliDocs AI</span>
          </Link>
          <button
            type="button"
            className="mobile-menu-btn"
            onClick={onClose}
            aria-label="Close navigation menu"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <Button
          variant="primary"
          onClick={() => void handleNewConversation()}
          style={{ width: "100%" }}
        >
          <Plus size={16} aria-hidden="true" />
          New Conversation
        </Button>

        <nav className="sidebar-nav" aria-label="Main navigation">
          <NavLink to="/dashboard" className="sidebar-link" onClick={onClose}>
            <LayoutDashboard size={16} aria-hidden="true" />
            <span>Dashboard</span>
          </NavLink>
          <NavLink to="/chat" className="sidebar-link" onClick={onClose}>
            <MessageSquare size={16} aria-hidden="true" />
            <span>Chat</span>
          </NavLink>
          <NavLink to="/documents" className="sidebar-link" onClick={onClose}>
            <FileText size={16} aria-hidden="true" />
            <span>Documents</span>
          </NavLink>
          <NavLink to="/settings" className="sidebar-link" onClick={onClose}>
            <Settings size={16} aria-hidden="true" />
            <span>Settings</span>
          </NavLink>
        </nav>

        <div className="sidebar-section">
          <div className="sidebar-section-label">Recent Conversations</div>
          {conversations.length === 0 ? (
            <div className="mono-meta" style={{ padding: "0 8px" }}>
              No conversations yet
            </div>
          ) : (
            <div className="sidebar-conv-list">
              {conversations.slice(0, 8).map((conv) => (
                <NavLink
                  key={conv.id}
                  to={`/chat/${conv.id}`}
                  className="sidebar-conv-link"
                  onClick={onClose}
                  title={conv.title}
                >
                  {conv.title}
                </NavLink>
              ))}
            </div>
          )}
        </div>

        <div className="sidebar-footer">
          {user && (
            <div className="sidebar-user-meta">
              <div className="sidebar-user-name">{user.name}</div>
              <div className="sidebar-user-email">{user.email}</div>
            </div>
          )}
          <Button
            variant="secondary"
            onClick={handleLogout}
            style={{ width: "100%" }}
          >
            <LogOut size={15} aria-hidden="true" />
            Log Out
          </Button>
        </div>
      </aside>
    </>
  );
}
