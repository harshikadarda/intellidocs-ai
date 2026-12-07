interface DocumentStatusProps {
  status: string;
}

export function DocumentStatus({ status }: DocumentStatusProps) {
  const normalized = status.toLowerCase();
  const variantClass =
    normalized === "completed"
      ? "status-completed"
      : normalized === "failed"
        ? "status-failed"
        : "status-processing";

  return <span className={`status-badge ${variantClass}`}>{status}</span>;
}
