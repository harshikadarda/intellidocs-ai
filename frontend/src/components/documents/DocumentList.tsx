import { FileText } from "lucide-react";
import type { DocumentItem } from "../../types/document";
import { EmptyState } from "../common/EmptyState";
import { LoadingSpinner } from "../common/LoadingSpinner";
import { DocumentCard } from "./DocumentCard";

interface DocumentListProps {
  documents: DocumentItem[];
  loading: boolean;
  selectedDocumentId: string | null;
  loadingDetail: boolean;
  deletingId: string | null;
  onInspect: (documentId: string) => void;
  onRequestDelete: (document: DocumentItem) => void;
}

export function DocumentList({
  documents,
  loading,
  selectedDocumentId,
  loadingDetail,
  deletingId,
  onInspect,
  onRequestDelete,
}: DocumentListProps) {
  if (loading) {
    return <LoadingSpinner label="Loading uploaded documents..." />;
  }

  if (documents.length === 0) {
    return (
      <EmptyState
        icon={<FileText size={26} />}
        title="No documents uploaded yet"
        description="Upload a PDF or TXT file above. Extracted chunks and embeddings will appear here once processing completes."
      />
    );
  }

  return (
    <div className="item-list">
      {documents.map((doc) => (
        <DocumentCard
          key={doc.id}
          document={doc}
          isSelected={selectedDocumentId === doc.id}
          loadingDetail={loadingDetail}
          deleting={deletingId === doc.id}
          onInspect={onInspect}
          onRequestDelete={onRequestDelete}
        />
      ))}
    </div>
  );
}
