import { apiRequest } from "./api";
import type { ChatRequest, ChatResponse } from "../types/chat";

export async function sendChatMessage(
  token: string,
  payload: ChatRequest
): Promise<ChatResponse> {
  return apiRequest<ChatResponse>("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    token,
    timeoutMs: 90_000,
  });
}
