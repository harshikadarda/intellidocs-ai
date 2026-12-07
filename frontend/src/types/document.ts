export interface ChunkSummary {
  chunk_id: string;
  page_number: number;
  chunk_index: number;
  token_count: number;
  text: string;
}

export interface DocumentItem {
  id: string;
  filename: string;
  file_type: string;
  file_hash: string;
  file_size: number;
  status: string;
  chunk_count: number;
  created_at: string;
}

export interface DocumentUploadResponse extends DocumentItem {
  duplicate: boolean;
  message: string;
}

export interface DocumentDetailResponse extends DocumentItem {
  chunks: ChunkSummary[];
}

export interface DocumentListResponse {
  items: DocumentItem[];
  total: number;
}

export interface DocumentDeleteResponse {
  id: string;
  deleted: boolean;
  message: string;
}
