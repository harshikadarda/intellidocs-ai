import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { AuthProvider } from "../contexts/AuthContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderAt(initialRoute: string) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[initialRoute]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthProvider>
  );
}

describe("Authentication & Protected Routing", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("redirects unauthenticated users from protected routes to /login", async () => {
    renderAt("/documents");
    expect(await screen.findByText(/welcome back/i)).toBeInTheDocument();
  });

  it("validates login and registration inputs on the client", async () => {
    const user = userEvent.setup();
    renderAt("/login");

    await user.type(screen.getByLabelText(/email/i), "not-an-email");
    await user.type(screen.getByLabelText(/password/i), "password123");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/valid email/i);

    cleanup();
    renderAt("/register");
    await user.type(screen.getByLabelText(/full name/i), "Ada Lovelace");
    await user.type(screen.getByLabelText(/^email$/i), "ada@example.com");
    await user.type(screen.getByLabelText(/password/i), "short");
    await user.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/at least 8/i);
  });

  it("logs in successfully, redirects to /dashboard, and clears session on logout", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/auth/login")) {
        return jsonResponse({
          access_token: "jwt-token-123",
          token_type: "bearer",
          expires_in: 1800,
          user: {
            id: "u-1",
            name: "Ada Lovelace",
            email: "ada@example.com",
            created_at: "2026-12-07T00:00:00Z",
          },
        });
      }
      if (url.endsWith("/api/documents")) {
        return jsonResponse({ items: [], total: 0 });
      }
      if (url.endsWith("/api/conversations")) {
        return jsonResponse({ items: [], total: 0 });
      }
      if (url.endsWith("/health")) {
        return jsonResponse({
          status: "ok",
          service: "IntelliDocs AI",
          version: "0.1.0",
          environment: "test",
          phase: "phase-5-rag",
          timestamp: "2026-12-07T00:00:00Z",
          max_upload_size_mb: 20,
          checks: {
            api: "ok",
            config: "ok",
            database: "ok",
            ai_provider: "gemini",
            ai_configured: true,
            openai_configured: false,
          },
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    renderAt("/login");
    await user.type(screen.getByLabelText(/email/i), "ada@example.com");
    await user.type(screen.getByLabelText(/password/i), "StrongPass123!");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByText(/welcome, ada lovelace/i)).toBeInTheDocument();
    expect(localStorage.getItem("intellidocs_access_token")).toBe("jwt-token-123");
    expect(fetchMock).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /log out/i }));
    await waitFor(() => {
      expect(localStorage.getItem("intellidocs_access_token")).toBeNull();
    });
    expect(await screen.findByText(/welcome back/i)).toBeInTheDocument();
  });

  it("displays backend error on failed login", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse({ detail: "Invalid email or password" }, 401)
    );

    renderAt("/login");
    await user.type(screen.getByLabelText(/email/i), "ada@example.com");
    await user.type(screen.getByLabelText(/password/i), "WrongPass!");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /invalid email or password/i
    );
  });
});
