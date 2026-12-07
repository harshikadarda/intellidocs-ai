import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { BrandLogo } from "../components/common/BrandLogo";
import { Button } from "../components/common/Button";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { Input } from "../components/common/Input";
import { LoadingSpinner } from "../components/common/LoadingSpinner";
import { VideoAtmosphere } from "../components/common/VideoAtmosphere";
import { useAuth } from "../hooks/useAuth";
import { validateLoginInput } from "../utils/validators";

export function LoginPage() {
  const { user, initializing, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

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
    const validationErr = validateLoginInput(email, password);
    if (validationErr) {
      setError(validationErr);
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      await login({ email: email.trim(), password });
      const fromPath =
        (location.state as { from?: { pathname?: string } } | null)?.from
          ?.pathname ?? "/dashboard";
      navigate(fromPath === "/login" ? "/dashboard" : fromPath, {
        replace: true,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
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

        <div className="eyebrow">Sign In</div>
        <h1 className="page-heading" style={{ fontSize: "1.6rem" }}>
          Welcome back
        </h1>
        <p className="page-lead" style={{ marginBottom: "24px", fontSize: "0.9rem" }}>
          Your Documents. One Intelligent Assistant.
        </p>

        <ErrorMessage message={error} onDismiss={() => setError(null)} />

        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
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
            label="Password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Enter your password"
            autoComplete="current-password"
            required
          />

          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "Signing in..." : "Sign In"}
          </Button>
        </form>

        <p className="mono-meta" style={{ marginTop: "20px", marginBottom: 0 }}>
          Need an account?{" "}
          <Link to="/register" style={{ color: "var(--color-text-primary)" }}>
            Create one here
          </Link>
        </p>
      </main>
    </div>
  );
}
