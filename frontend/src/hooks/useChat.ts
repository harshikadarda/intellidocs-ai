import { useCallback, useState } from "react";
import { sendChatMessage } from "../services/chatService";
import type { ChatResponse } from "../types/chat";
import type { ConversationMessage } from "../types/conversation";
import { useAuth } from "./useAuth";

export function useChat() {
  const { token } = useAuth();
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [sending, setSending] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const ask = useCallback(
    async (
      question: string,
      conversationId: string | null,
      documentIds: string[]
    ): Promise<ChatResponse | null> => {
      if (!token) return null;
      setError(null);
      setSending(true);
      try {
        const res = await sendChatMessage(token, {
          question,
          conversation_id: conversationId,
          document_ids: documentIds,
        });

        const userMsg: ConversationMessage = {
          id: res.user_message_id,
          conversation_id: res.conversation_id,
          role: "user",
          content: res.question,
          sources: [],
          created_at: res.created_at,
        };
        const assistantMsg: ConversationMessage = {
          id: res.assistant_message_id,
          conversation_id: res.conversation_id,
          role: "assistant",
          content: res.answer,
          sources: res.citations,
          created_at: res.created_at,
        };
        setMessages((prev) => [...prev, userMsg, assistantMsg]);
        return res;
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to generate answer"
        );
        return null;
      } finally {
        setSending(false);
      }
    },
    [token]
  );

  return {
    messages,
    setMessages,
    sending,
    error,
    setError,
    ask,
  };
}
