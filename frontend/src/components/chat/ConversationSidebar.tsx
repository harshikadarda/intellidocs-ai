import { Plus, Trash2 } from "lucide-react";
import type { ConversationItem } from "../../types/conversation";
import { formatDateTime } from "../../utils/formatters";
import { Button } from "../common/Button";
import { LoadingSpinner } from "../common/LoadingSpinner";

interface ConversationSidebarProps {
  conversations: ConversationItem[];
  activeConversationId: string | null;
  loading: boolean;
  onSelect: (conversationId: string) => void;
  onNew: () => void;
  onRequestDelete: (conversation: ConversationItem) => void;
}

export function ConversationSidebar({
  conversations,
  activeConversationId,
  loading,
  onSelect,
  onNew,
  onRequestDelete,
}: ConversationSidebarProps) {
  return (
    <aside className="chat-conv-panel" aria-label="Conversation history">
      <Button variant="primary" onClick={onNew} style={{ width: "100%" }}>
        <Plus size={15} aria-hidden="true" />
        New Conversation
      </Button>

      <div className="sidebar-section-label" style={{ padding: 0 }}>
        Conversations ({conversations.length})
      </div>

      {loading ? (
        <LoadingSpinner label="Loading history..." />
      ) : conversations.length === 0 ? (
        <p className="mono-meta" style={{ margin: 0 }}>
          Ask a question to start your first conversation.
        </p>
      ) : (
        <div className="chat-conv-items">
          {conversations.map((conv) => {
            const isActive = conv.id === activeConversationId;
            return (
              <div
                key={conv.id}
                className={`chat-conv-item ${isActive ? "active" : ""}`}
              >
                <button
                  type="button"
                  className="chat-conv-select"
                  onClick={() => onSelect(conv.id)}
                >
                  <span className="chat-conv-title">{conv.title}</span>
                  <span className="mono-meta">
                    {formatDateTime(conv.updated_at)}
                  </span>
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => onRequestDelete(conv)}
                  aria-label={`Delete conversation ${conv.title}`}
                >
                  <Trash2 size={14} aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </aside>
  );
}
