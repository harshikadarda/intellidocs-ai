export function validateEmail(email: string): string | null {
  const trimmed = email.trim();
  if (!trimmed) return "Email address is required.";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
    return "Please enter a valid email address.";
  }
  return null;
}

export function validateRegistrationInput(
  name: string,
  email: string,
  password: string
): string | null {
  if (name.trim().length < 2) {
    return "Full name must be at least 2 characters.";
  }
  const emailErr = validateEmail(email);
  if (emailErr) return emailErr;
  if (password.length < 8) {
    return "Password must be at least 8 characters long.";
  }
  return null;
}

export function validateLoginInput(email: string, password: string): string | null {
  const emailErr = validateEmail(email);
  if (emailErr) return emailErr;
  if (!password) return "Password is required.";
  return null;
}

export function validateDocumentFile(
  file: File,
  maxUploadSizeMb: number
): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (ext !== "pdf" && ext !== "txt") {
    return "Unsupported file type. Only .pdf and .txt files are allowed.";
  }
  if (file.size === 0) {
    return "The selected file is empty (0 bytes).";
  }
  const maxBytes = maxUploadSizeMb * 1024 * 1024;
  if (file.size > maxBytes) {
    return `File size exceeds the ${maxUploadSizeMb} MB upload limit.`;
  }
  return null;
}

export function validateQuestion(question: string): string | null {
  const trimmed = question.trim();
  if (!trimmed) return "Please enter a question before sending.";
  if (trimmed.length > 2000) {
    return "Question cannot exceed 2000 characters.";
  }
  return null;
}
