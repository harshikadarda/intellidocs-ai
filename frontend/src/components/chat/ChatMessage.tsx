import { Check, Copy } from "lucide-react";
import { useState } from "react";
import type { ConversationMessage } from "../../types/conversation";
import { formatDateTime } from "../../utils/formatters";
import { Button } from "../common/Button";
import { SourceCitation, groupCitationsByDocument } from "./SourceCitation";

interface ChatMessageProps {
  message: ConversationMessage;
}

export function ChatMessage({ message }: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const isUser = message.role === "user";
  const groupedSources = isUser
    ? []
    : groupCitationsByDocument(message.sources ?? []);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable in some environments
    }
  }

  return (
    <article
      className={`chat-message ${
        isUser ? "chat-message-user" : "chat-message-assistant"
      }`}
    >
      <div className="chat-message-header">
        <span className="mono-meta" style={{ fontWeight: 600 }}>
          {isUser ? "YOU" : "INTELLIDOCS AI"} · {formatDateTime(message.created_at)}
        </span>

        {!isUser && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void handleCopy()}
            aria-label="Copy response"
          >
            {copied ? (
              <>
                <Check size={14} aria-hidden="true" />
                Copied
              </>
            ) : (
              <>
                <Copy size={14} aria-hidden="true" />
                Copy
              </>
            )}
          </Button>
        )}
      </div>

      <div className="chat-message-body">{message.content}</div>

      {!isUser && groupedSources.length > 0 && (
        <div className="citations-section" aria-label="Source citations">
          <span className="mono-meta">Sources:</span>
          <div className="citation-chip-list">
            {groupedSources.map((group) => (
              <SourceCitation key={group.document_id} citation={group} />
            ))}
          </div>
        </div>
      )}
    </article>
  );
}
