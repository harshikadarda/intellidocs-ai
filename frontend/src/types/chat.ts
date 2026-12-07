export interface SourceCitation {
  document_id: string;
  filename: string;
  page_number: number | null;
  chunk_id: string;
  relevant_excerpt: string;
}

export interface TokenUsage {
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
}

export interface ChatRequest {
  question: string;
  conversation_id?: string | null;
  document_ids?: string[];
  top_k?: number | null;
  similarity_threshold?: number | null;
}

export interface ChatResponse {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  question: string;
  answer: string;
  citations: SourceCitation[];
  has_sufficient_context: boolean;
  retrieved_chunk_count: number;
  model: string | null;
  usage: TokenUsage | null;
  created_at: string;
}
