import { MessageSquare } from "lucide-react";
import { useEffect, useRef } from "react";
import type { ConversationMessage } from "../../types/conversation";
import type { DocumentItem } from "../../types/document";
import { EmptyState } from "../common/EmptyState";
import { ErrorMessage } from "../common/ErrorMessage";
import { LoadingSpinner } from "../common/LoadingSpinner";
import { ChatInput } from "./ChatInput";
import { ChatMessage } from "./ChatMessage";
import { DocumentSelector } from "./DocumentSelector";

interface ChatWindowProps {
  messages: ConversationMessage[];
  loadingHistory: boolean;
  sending: boolean;
  error: string | null;
  documents: DocumentItem[];
  selectedDocumentIds: string[];
  onToggleDocument: (documentId: string) => void;
  onClearDocuments: () => void;
  onSend: (question: string) => Promise<void>;
  onDismissError: () => void;
}

export function ChatWindow({
  messages,
  loadingHistory,
  sending,
  error,
  documents,
  selectedDocumentIds,
  onToggleDocument,
  onClearDocuments,
  onSend,
  onDismissError,
}: ChatWindowProps) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, sending]);

  return (
    <div className="chat-main-panel">
      <DocumentSelector
        documents={documents}
        selectedIds={selectedDocumentIds}
        onToggle={onToggleDocument}
        onClear={onClearDocuments}
      />

      <div className="chat-messages-area">
        <ErrorMessage message={error} onDismiss={onDismissError} />

        {loadingHistory ? (
          <LoadingSpinner label="Loading conversation history..." />
        ) : messages.length === 0 ? (
          <EmptyState
            icon={<MessageSquare size={28} />}
            title="Ask IntelliDocs AI"
            description="Ask any question across your uploaded PDF and TXT documents. Answers are grounded strictly in retrieved passages and include source citations."
          />
        ) : (
          messages.map((msg) => <ChatMessage key={msg.id} message={msg} />)
        )}

        {sending && (
          <div className="chat-message chat-message-assistant">
            <LoadingSpinner label="Searching documents and generating grounded answer..." />
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      <ChatInput disabled={sending || loadingHistory} onSend={onSend} />
    </div>
  );
}
