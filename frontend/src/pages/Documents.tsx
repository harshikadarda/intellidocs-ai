import { RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button } from "../components/common/Button";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { Modal } from "../components/common/Modal";
import { DocumentList } from "../components/documents/DocumentList";
import { DocumentUpload } from "../components/documents/DocumentUpload";
import { useDocuments } from "../hooks/useDocuments";
import type { DocumentItem } from "../types/document";
import { formatPageLabel } from "../utils/formatters";

export function DocumentsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    documents,
    loading,
    uploading,
    deletingId,
    selectedDoc,
    loadingDetail,
    maxUploadSizeMb,
    error,
    notice,
    setError,
    setSelectedDoc,
    refresh,
    upload,
    inspect,
    remove,
  } = useDocuments();

  const [pendingDelete, setPendingDelete] = useState<DocumentItem | null>(null);

  const requestedDocId = searchParams.get("doc");
  useEffect(() => {
    if (
      requestedDocId &&
      !loading &&
      documents.some((d) => d.id === requestedDocId && d.status === "completed") &&
      selectedDoc?.id !== requestedDocId
    ) {
      void inspect(requestedDocId);
    }
  }, [requestedDocId, loading, documents, selectedDoc, inspect]);

  async function confirmDelete() {
    if (!pendingDelete) return;
    const ok = await remove(pendingDelete.id);
    if (ok) {
      setPendingDelete(null);
    }
  }

  return (
    <div>
      <div className="eyebrow">Document Management</div>
      <h1 className="page-heading">Documents</h1>
      <p className="page-lead">
        Upload PDF and TXT files, track ingestion status, inspect extracted chunks,
        or remove documents and their ChromaDB vectors.
      </p>

      <DocumentUpload
        maxUploadSizeMb={maxUploadSizeMb}
        uploading={uploading}
        onUpload={async (file) => {
          await upload(file);
        }}
        onValidationError={(msg) => setError(msg)}
      />

      {notice && (
        <div className="alert-success" role="status">
          {notice}
        </div>
      )}

      <ErrorMessage message={error} onDismiss={() => setError(null)} />

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            Uploaded Documents ({documents.length})
          </h2>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void refresh()}
            disabled={loading}
          >
            <RefreshCw size={14} aria-hidden="true" />
            {loading ? "Refreshing..." : "Refresh"}
          </Button>
        </div>

        <DocumentList
          documents={documents}
          loading={loading}
          selectedDocumentId={selectedDoc?.id ?? null}
          loadingDetail={loadingDetail}
          deletingId={deletingId}
          onInspect={(id) => void inspect(id)}
          onRequestDelete={(doc) => setPendingDelete(doc)}
        />
      </div>

      {selectedDoc && (
        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">
              Extracted Chunks — {selectedDoc.filename} ({selectedDoc.chunks.length})
            </h2>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setSelectedDoc(null);
                if (requestedDocId) {
                  setSearchParams({});
                }
              }}
            >
              Close
            </Button>
          </div>

          <div className="chunk-preview-list">
            {selectedDoc.chunks.map((chunk) => (
              <div key={chunk.chunk_id} className="chunk-preview-card">
                <div className="mono-meta" style={{ marginBottom: "8px" }}>
                  {selectedDoc.file_type === "txt"
                    ? formatPageLabel(null)
                    : formatPageLabel(chunk.page_number)}{" "}
                  · Chunk #{chunk.chunk_index} · {chunk.token_count} tokens
                </div>
                <pre className="chunk-preview-text">{chunk.text}</pre>
              </div>
            ))}
          </div>
        </div>
      )}

      <Modal
        open={Boolean(pendingDelete)}
        title="Delete Document"
        confirmLabel="Delete Document"
        confirmVariant="danger"
        busy={Boolean(deletingId)}
        onClose={() => setPendingDelete(null)}
        onConfirm={() => void confirmDelete()}
      >
        <p style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          Are you sure you want to delete{" "}
          <strong>{pendingDelete?.filename}</strong>? This permanently removes the
          file, database record, and associated ChromaDB vectors.
        </p>
      </Modal>
    </div>
  );
}
