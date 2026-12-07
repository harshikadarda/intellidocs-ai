import { Send } from "lucide-react";
import { useState, type FormEvent, type KeyboardEvent } from "react";
import { validateQuestion } from "../../utils/validators";
import { Button } from "../common/Button";

interface ChatInputProps {
  disabled: boolean;
  onSend: (question: string) => Promise<void>;
}

export function ChatInput({ disabled, onSend }: ChatInputProps) {
  const [question, setQuestion] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  async function submitQuestion() {
    const err = validateQuestion(question);
    if (err) {
      setValidationError(err);
      return;
    }

    const toSend = question.trim();
    setValidationError(null);
    setQuestion("");
    await onSend(toSend);
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!disabled) {
      void submitQuestion();
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!disabled) {
        void submitQuestion();
      }
    }
  }

  return (
    <form className="chat-input-bar" onSubmit={handleSubmit}>
      {validationError && (
        <div className="field-error" role="alert">
          {validationError}
        </div>
      )}
      <div className="chat-input-row">
        <label htmlFor="chat-question-input" className="sr-only">
          Ask a question about your uploaded documents
        </label>
        <textarea
          id="chat-question-input"
          className="chat-textarea"
          value={question}
          onChange={(e) => {
            setQuestion(e.target.value);
            if (validationError) setValidationError(null);
          }}
          onKeyDown={handleKeyDown}
          placeholder="Ask a question about your uploaded documents... (Enter to send, Shift+Enter for new line)"
          disabled={disabled}
          rows={2}
        />
        <Button
          type="submit"
          variant="primary"
          disabled={disabled || !question.trim()}
        >
          <Send size={15} aria-hidden="true" />
          {disabled ? "Generating..." : "Send"}
        </Button>
      </div>
    </form>
  );
}
