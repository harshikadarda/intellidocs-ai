import { ArrowUpRight, FileText } from "lucide-react";
import { Link } from "react-router-dom";
import type { SourceCitation as SourceCitationType } from "../../types/chat";
import { formatPageLabel } from "../../utils/formatters";

export interface GroupedSourceCitation {
  document_id: string;
  filename: string;
  pages: number[];
}

export function groupCitationsByDocument(
  citations: SourceCitationType[]
): GroupedSourceCitation[] {
  const map = new Map<string, GroupedSourceCitation>();

  for (const item of citations) {
    let group = map.get(item.document_id);
    if (!group) {
      group = {
        document_id: item.document_id,
        filename: item.filename,
        pages: [],
      };
      map.set(item.document_id, group);
    }
    if (
      typeof item.page_number === "number" &&
      !group.pages.includes(item.page_number)
    ) {
      group.pages.push(item.page_number);
    }
  }

  for (const group of map.values()) {
    group.pages.sort((a, b) => a - b);
  }

  return Array.from(map.values());
}

function formatPagesSummary(pages: number[]): string {
  if (pages.length === 0) return formatPageLabel(null);
  if (pages.length === 1) return formatPageLabel(pages[0]);
  return `Pages ${pages.join(", ")}`;
}

interface SourceCitationProps {
  citation: GroupedSourceCitation;
}

export function SourceCitation({ citation }: SourceCitationProps) {
  const pageLabel = formatPagesSummary(citation.pages);

  return (
    <Link
      to={`/documents?doc=${encodeURIComponent(citation.document_id)}`}
      className="citation-chip"
      title={`View ${citation.filename} in Documents`}
    >
      <FileText size={13} aria-hidden="true" />
      <span className="citation-chip-name">{citation.filename}</span>
      <span className="citation-chip-page">{pageLabel}</span>
      <ArrowUpRight size={13} aria-hidden="true" />
    </Link>
  );
}
