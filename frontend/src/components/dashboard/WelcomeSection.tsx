import { MessageSquare, Upload } from "lucide-react";
import { Link } from "react-router-dom";

interface WelcomeSectionProps {
  userName: string;
}

export function WelcomeSection({ userName }: WelcomeSectionProps) {
  return (
    <div className="panel dashboard-hero-panel">
      <div className="eyebrow">Workspace Overview · RAG &amp; LLM Engine</div>
      <h1 className="page-heading">Welcome, {userName}</h1>
      <p className="page-lead" style={{ marginBottom: "20px" }}>
        Upload PDF and TXT documents, inspect extracted chunks, and ask grounded
        questions with verifiable source citations.
      </p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "12px" }}>
        <Link to="/documents" className="btn btn-primary">
          <Upload size={16} aria-hidden="true" />
          Upload Document
        </Link>
        <Link to="/chat" className="btn btn-secondary">
          <MessageSquare size={16} aria-hidden="true" />
          Open AI Chat
        </Link>
      </div>
    </div>
  );
}
