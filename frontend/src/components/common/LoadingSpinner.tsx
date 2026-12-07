import { Loader2 } from "lucide-react";

interface LoadingSpinnerProps {
  label?: string;
}

export function LoadingSpinner({ label = "Loading..." }: LoadingSpinnerProps) {
  return (
    <div className="spinner-wrap" role="status" aria-live="polite">
      <Loader2 size={16} className="spinner-icon" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}
