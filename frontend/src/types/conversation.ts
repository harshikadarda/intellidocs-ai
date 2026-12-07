import type { SourceCitation } from "./chat";

export interface ConversationMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | string;
  content: string;
  sources: SourceCitation[];
  created_at: string;
}

export interface ConversationItem {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationItem {
  messages: ConversationMessage[];
}

export interface ConversationListResponse {
  items: ConversationItem[];
  total: number;
}

export interface ConversationDeleteResponse {
  id: string;
  deleted: boolean;
  message: string;
}
