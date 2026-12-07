import { FileText } from "lucide-react";
import { Link } from "react-router-dom";
import type { DocumentItem } from "../../types/document";
import { formatBytes } from "../../utils/formatters";
import { EmptyState } from "../common/EmptyState";
import { DocumentStatus } from "../documents/DocumentStatus";

interface RecentDocumentsProps {
  documents: DocumentItem[];
  loading: boolean;
}

export function RecentDocuments({ documents, loading }: RecentDocumentsProps) {
  return (
    <div className="panel">
      <div className="panel-header">
        <h2 className="panel-title">Recent Documents</h2>
        <Link to="/documents" className="btn btn-secondary btn-sm">
          View All
        </Link>
      </div>

      {loading ? (
        <div>
          <div className="skeleton-line" />
          <div className="skeleton-line" />
        </div>
      ) : documents.length === 0 ? (
        <EmptyState
          icon={<FileText size={24} />}
          title="No documents uploaded"
          description="Upload a PDF or TXT file to index it into ChromaDB for semantic search."
          action={
            <Link to="/documents" className="btn btn-primary btn-sm">
              Upload First Document
            </Link>
          }
        />
      ) : (
        <div className="item-list">
          {documents.slice(0, 5).map((doc) => (
            <Link
              key={doc.id}
              to={`/documents?doc=${doc.id}`}
              className="item-row item-row-clickable"
            >
              <div>
                <div style={{ fontWeight: 600 }}>{doc.filename}</div>
                <div className="mono-meta">
                  {doc.file_type.toUpperCase()} · {formatBytes(doc.file_size)} ·{" "}
                  {doc.chunk_count} chunks
                </div>
              </div>
              <DocumentStatus status={doc.status} />
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
