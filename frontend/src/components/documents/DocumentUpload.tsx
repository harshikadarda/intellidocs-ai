import { Upload } from "lucide-react";
import {
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";
import { validateDocumentFile } from "../../utils/validators";
import { LoadingSpinner } from "../common/LoadingSpinner";

interface DocumentUploadProps {
  maxUploadSizeMb: number;
  uploading: boolean;
  onUpload: (file: File) => Promise<void>;
  onValidationError: (message: string) => void;
}

export function DocumentUpload({
  maxUploadSizeMb,
  uploading,
  onUpload,
  onValidationError,
}: DocumentUploadProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [dragActive, setDragActive] = useState(false);

  async function processFile(file: File) {
    const validationError = validateDocumentFile(file, maxUploadSizeMb);
    if (validationError) {
      onValidationError(validationError);
      return;
    }

    await onUpload(file);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) {
      void processFile(file);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    event.stopPropagation();
    setDragActive(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      void processFile(file);
    }
  }

  return (
    <div
      className={`dropzone ${dragActive ? "dropzone-active" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragActive(true);
      }}
      onDragLeave={() => setDragActive(false)}
      onDrop={handleDrop}
    >
      <input
        ref={fileInputRef}
        id="document-file-input"
        type="file"
        accept=".pdf,.txt"
        onChange={handleChange}
        disabled={uploading}
        className="sr-only"
      />
      <div style={{ marginBottom: "10px" }} aria-hidden="true">
        <Upload size={26} />
      </div>
      <div style={{ fontWeight: 600, fontSize: "1.05rem", marginBottom: "6px" }}>
        {uploading
          ? "Uploading and indexing document (synchronous server processing)..."
          : "Drag and drop a PDF or TXT file here"}
      </div>
      <div className="mono-meta" style={{ marginBottom: "18px" }}>
        Supported formats: .pdf, .txt · Maximum size: {maxUploadSizeMb} MB
      </div>
      {uploading ? (
        <LoadingSpinner label="Extracting text, chunking, and generating embeddings..." />
      ) : (
        <label htmlFor="document-file-input" className="btn btn-primary">
          Choose File
        </label>
      )}
    </div>
  );
}
