import { CheckSquare, Square } from "lucide-react";
import type { DocumentItem } from "../../types/document";

interface DocumentSelectorProps {
  documents: DocumentItem[];
  selectedIds: string[];
  onToggle: (documentId: string) => void;
  onClear: () => void;
}

export function DocumentSelector({
  documents,
  selectedIds,
  onToggle,
  onClear,
}: DocumentSelectorProps) {
  const readyDocs = documents.filter((doc) => doc.status === "completed");

  return (
    <div className="doc-selector-bar">
      <span className="mono-meta">Scope:</span>
      <button
        type="button"
        className={`doc-chip ${selectedIds.length === 0 ? "selected" : ""}`}
        onClick={onClear}
      >
        All Documents ({readyDocs.length})
      </button>

      {readyDocs.map((doc) => {
        const isSelected = selectedIds.includes(doc.id);
        return (
          <button
            key={doc.id}
            type="button"
            className={`doc-chip ${isSelected ? "selected" : ""}`}
            onClick={() => onToggle(doc.id)}
            aria-pressed={isSelected}
          >
            {isSelected ? (
              <CheckSquare size={12} aria-hidden="true" />
            ) : (
              <Square size={12} aria-hidden="true" />
            )}
            <span>{doc.filename}</span>
          </button>
        );
      })}
    </div>
  );
}
