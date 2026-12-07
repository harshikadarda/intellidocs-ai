import { apiRequest } from "./api";
import type {
  ConversationDeleteResponse,
  ConversationDetail,
  ConversationItem,
  ConversationListResponse,
} from "../types/conversation";

export async function listConversations(
  token: string
): Promise<ConversationListResponse> {
  return apiRequest<ConversationListResponse>("/api/conversations", {
    method: "GET",
    token,
  });
}

export async function createConversation(
  token: string,
  title = "New Conversation"
): Promise<ConversationItem> {
  return apiRequest<ConversationItem>("/api/conversations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
    token,
  });
}

export async function getConversationDetail(
  token: string,
  conversationId: string
): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(`/api/conversations/${conversationId}`, {
    method: "GET",
    token,
  });
}

export async function deleteConversation(
  token: string,
  conversationId: string
): Promise<ConversationDeleteResponse> {
  return apiRequest<ConversationDeleteResponse>(
    `/api/conversations/${conversationId}`,
    {
      method: "DELETE",
      token,
    }
  );
}
