import { apiRequest } from "./api";
import type {
  DocumentDeleteResponse,
  DocumentDetailResponse,
  DocumentListResponse,
  DocumentUploadResponse,
} from "../types/document";

export async function listDocuments(token: string): Promise<DocumentListResponse> {
  return apiRequest<DocumentListResponse>("/api/documents", {
    method: "GET",
    token,
  });
}

export async function getDocumentDetail(
  token: string,
  documentId: string
): Promise<DocumentDetailResponse> {
  return apiRequest<DocumentDetailResponse>(`/api/documents/${documentId}`, {
    method: "GET",
    token,
  });
}

export async function uploadDocument(
  token: string,
  file: File
): Promise<DocumentUploadResponse> {
  const formData = new FormData();
  formData.append("file", file);

  return apiRequest<DocumentUploadResponse>("/api/documents/upload", {
    method: "POST",
    body: formData,
    token,
    timeoutMs: 120_000,
  });
}

export async function deleteDocument(
  token: string,
  documentId: string
): Promise<DocumentDeleteResponse> {
  return apiRequest<DocumentDeleteResponse>(`/api/documents/${documentId}`, {
    method: "DELETE",
    token,
  });
}
