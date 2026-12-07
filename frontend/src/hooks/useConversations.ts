import { useCallback, useEffect, useState } from "react";
import {
  createConversation,
  deleteConversation,
  getConversationDetail,
  listConversations,
} from "../services/conversationService";
import type {
  ConversationDetail,
  ConversationItem,
} from "../types/conversation";
import { useAuth } from "./useAuth";

export function useConversations() {
  const { token } = useAuth();
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!token) {
      setConversations([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await listConversations(token);
      setConversations(res.items);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load conversations"
      );
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const create = useCallback(
    async (title = "New Conversation"): Promise<ConversationItem | null> => {
      if (!token) return null;
      setError(null);
      try {
        const created = await createConversation(token, title);
        await refresh();
        return created;
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to create conversation"
        );
        return null;
      }
    },
    [token, refresh]
  );

  const loadDetail = useCallback(
    async (conversationId: string): Promise<ConversationDetail | null> => {
      if (!token) return null;
      setError(null);
      try {
        return await getConversationDetail(token, conversationId);
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to load conversation"
        );
        return null;
      }
    },
    [token]
  );

  const remove = useCallback(
    async (conversationId: string): Promise<boolean> => {
      if (!token) return false;
      setError(null);
      try {
        await deleteConversation(token, conversationId);
        await refresh();
        return true;
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to delete conversation"
        );
        return false;
      }
    },
    [token, refresh]
  );

  return {
    conversations,
    loading,
    error,
    setError,
    refresh,
    create,
    loadDetail,
    remove,
  };
}
