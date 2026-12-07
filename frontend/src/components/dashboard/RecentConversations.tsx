import { MessageSquare } from "lucide-react";
import { Link } from "react-router-dom";
import type { ConversationItem } from "../../types/conversation";
import { formatDateTime } from "../../utils/formatters";
import { EmptyState } from "../common/EmptyState";

interface RecentConversationsProps {
  conversations: ConversationItem[];
  loading: boolean;
}

export function RecentConversations({
  conversations,
  loading,
}: RecentConversationsProps) {
  return (
    <div className="panel">
      <div className="panel-header">
        <h2 className="panel-title">Recent Conversations</h2>
        <Link to="/chat" className="btn btn-secondary btn-sm">
          Open Chat
        </Link>
      </div>

      {loading ? (
        <div>
          <div className="skeleton-line" />
          <div className="skeleton-line" />
        </div>
      ) : conversations.length === 0 ? (
        <EmptyState
          icon={<MessageSquare size={24} />}
          title="No conversations yet"
          description="Start an AI chat session to ask questions across your uploaded documents."
          action={
            <Link to="/chat" className="btn btn-primary btn-sm">
              Start Asking Questions
            </Link>
          }
        />
      ) : (
        <div className="item-list">
          {conversations.slice(0, 5).map((conv) => (
            <Link
              key={conv.id}
              to={`/chat/${conv.id}`}
              className="item-row item-row-clickable"
            >
              <div style={{ minWidth: 0 }}>
                <div style={{ fontWeight: 600 }}>{conv.title}</div>
                <div className="mono-meta">
                  Updated {formatDateTime(conv.updated_at)}
                </div>
              </div>
              <span className="mono-meta">Open →</span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
