import { useCallback, useEffect, useState } from "react";
import { useNavigate, useOutletContext, useParams } from "react-router-dom";
import { ChatWindow } from "../components/chat/ChatWindow";
import { ConversationSidebar } from "../components/chat/ConversationSidebar";
import { Modal } from "../components/common/Modal";
import { useChat } from "../hooks/useChat";
import { useConversations } from "../hooks/useConversations";
import { useDocuments } from "../hooks/useDocuments";
import type { ConversationItem } from "../types/conversation";

interface LayoutOutletContext {
  refreshSidebarConversations?: () => Promise<void>;
}

export function ChatPage() {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const navigate = useNavigate();
  const outletContext = useOutletContext<LayoutOutletContext | null>();

  const { documents } = useDocuments();
  const {
    conversations,
    loading: loadingConvs,
    error: convError,
    refresh: refreshConvs,
    loadDetail,
    remove: removeConversation,
  } = useConversations();
  const {
    messages,
    setMessages,
    sending,
    error: chatError,
    setError: setChatError,
    ask,
  } = useChat();

  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [loadingHistory, setLoadingHistory] = useState<boolean>(false);
  const [pendingDelete, setPendingDelete] = useState<ConversationItem | null>(
    null
  );
  const [deletingConv, setDeletingConv] = useState<boolean>(false);

  useEffect(() => {
    let cancelled = false;

    async function fetchHistory() {
      if (!conversationId) {
        setMessages([]);
        setLoadingHistory(false);
        return;
      }

      setLoadingHistory(true);
      setChatError(null);
      const detail = await loadDetail(conversationId);
      if (!cancelled) {
        if (detail) {
          setMessages(detail.messages);
        } else {
          setMessages([]);
        }
        setLoadingHistory(false);
      }
    }

    void fetchHistory();
    return () => {
      cancelled = true;
    };
  }, [conversationId, loadDetail, setMessages, setChatError]);

  const toggleDocument = useCallback((docId: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  }, []);

  async function handleSendQuestion(question: string) {
    const res = await ask(question, conversationId ?? null, selectedDocIds);
    if (res) {
      await refreshConvs();
      await outletContext?.refreshSidebarConversations?.();
      if (!conversationId) {
        navigate(`/chat/${res.conversation_id}`, { replace: true });
      }
    }
  }

  async function confirmDeleteConversation() {
    if (!pendingDelete) return;
    setDeletingConv(true);
    const deleted = await removeConversation(pendingDelete.id);
    setDeletingConv(false);
    if (deleted) {
      const deletedId = pendingDelete.id;
      setPendingDelete(null);
      await outletContext?.refreshSidebarConversations?.();
      if (conversationId === deletedId) {
        setMessages([]);
        navigate("/chat", { replace: true });
      }
    }
  }

  return (
    <div className="chat-workspace">
      <ConversationSidebar
        conversations={conversations}
        activeConversationId={conversationId ?? null}
        loading={loadingConvs}
        onSelect={(id) => navigate(`/chat/${id}`)}
        onNew={() => {
          setMessages([]);
          setChatError(null);
          navigate("/chat");
        }}
        onRequestDelete={(conv) => setPendingDelete(conv)}
      />

      <ChatWindow
        messages={messages}
        loadingHistory={loadingHistory}
        sending={sending}
        error={chatError || convError}
        documents={documents}
        selectedDocumentIds={selectedDocIds}
        onToggleDocument={toggleDocument}
        onClearDocuments={() => setSelectedDocIds([])}
        onSend={handleSendQuestion}
        onDismissError={() => setChatError(null)}
      />

      <Modal
        open={Boolean(pendingDelete)}
        title="Delete Conversation"
        confirmLabel="Delete Conversation"
        confirmVariant="danger"
        busy={deletingConv}
        onClose={() => setPendingDelete(null)}
        onConfirm={() => void confirmDeleteConversation()}
      >
        <p style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          Are you sure you want to delete{" "}
          <strong>{pendingDelete?.title}</strong>? All persisted messages in this
          conversation will be permanently removed.
        </p>
      </Modal>
    </div>
  );
}
