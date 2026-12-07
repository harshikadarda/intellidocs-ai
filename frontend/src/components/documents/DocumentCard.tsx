import { Eye, Trash2 } from "lucide-react";
import type { DocumentItem } from "../../types/document";
import { formatBytes, formatDateTime } from "../../utils/formatters";
import { Button } from "../common/Button";
import { DocumentStatus } from "./DocumentStatus";

interface DocumentCardProps {
  document: DocumentItem;
  isSelected: boolean;
  loadingDetail: boolean;
  deleting: boolean;
  onInspect: (documentId: string) => void;
  onRequestDelete: (document: DocumentItem) => void;
}

export function DocumentCard({
  document,
  isSelected,
  loadingDetail,
  deleting,
  onInspect,
  onRequestDelete,
}: DocumentCardProps) {
  return (
    <div className="item-row">
      <div style={{ minWidth: 0 }}>
        <div style={{ fontWeight: 600, wordBreak: "break-word" }}>
          {document.filename}
        </div>
        <div className="mono-meta" style={{ marginTop: "4px" }}>
          {document.file_type.toUpperCase()} · {formatBytes(document.file_size)} ·{" "}
          {document.chunk_count} chunks · Uploaded {formatDateTime(document.created_at)}
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
        <DocumentStatus status={document.status} />
        <Button
          variant="secondary"
          size="sm"
          onClick={() => onInspect(document.id)}
          disabled={loadingDetail || document.status !== "completed"}
        >
          <Eye size={14} aria-hidden="true" />
          {isSelected ? "Hide Chunks" : "View Chunks"}
        </Button>
        <Button
          variant="danger"
          size="sm"
          onClick={() => onRequestDelete(document)}
          disabled={deleting}
        >
          <Trash2 size={14} aria-hidden="true" />
          {deleting ? "Deleting..." : "Delete"}
        </Button>
      </div>
    </div>
  );
}
