import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { BrandLogo } from "../components/common/BrandLogo";
import { Button } from "../components/common/Button";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { Input } from "../components/common/Input";
import { LoadingSpinner } from "../components/common/LoadingSpinner";
import { VideoAtmosphere } from "../components/common/VideoAtmosphere";
import { useAuth } from "../hooks/useAuth";
import { validateRegistrationInput } from "../utils/validators";

export function RegisterPage() {
  const { user, initializing, register } = useAuth();
  const navigate = useNavigate();

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (initializing) {
    return (
      <div className="auth-page">
        <LoadingSpinner label="Checking session..." />
      </div>
    );
  }

  if (user) {
    return <Navigate to="/dashboard" replace />;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const validationErr = validateRegistrationInput(name, email, password);
    if (validationErr) {
      setError(validationErr);
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      await register({
        name: name.trim(),
        email: email.trim(),
        password,
      });
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-page">
      <VideoAtmosphere variant="auth" />
      <main className="auth-card">
        <div style={{ display: "flex", alignItems: "center", gap: "10px", marginBottom: "18px" }}>
          <BrandLogo size={24} />
          <span style={{ fontWeight: 700, fontSize: "1.1rem" }}>IntelliDocs AI</span>
        </div>

        <div className="eyebrow">Create Account</div>
        <h1 className="page-heading" style={{ fontSize: "1.6rem" }}>
          Register for IntelliDocs AI
        </h1>
        <p className="page-lead" style={{ marginBottom: "24px", fontSize: "0.9rem" }}>
          Your Documents. One Intelligent Assistant.
        </p>

        <ErrorMessage message={error} onDismiss={() => setError(null)} />

        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
          <Input
            label="Full Name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Ada Lovelace"
            autoComplete="name"
            required
          />

          <Input
            label="Email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            autoComplete="email"
            required
          />

          <Input
            label="Password (minimum 8 characters)"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="At least 8 characters"
            autoComplete="new-password"
            required
          />

          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "Creating account..." : "Create Account"}
          </Button>
        </form>

        <p className="mono-meta" style={{ marginTop: "20px", marginBottom: 0 }}>
          Already registered?{" "}
          <Link to="/login" style={{ color: "var(--color-text-primary)" }}>
            Sign in
          </Link>
        </p>
      </main>
    </div>
  );
}
