import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { AuthProvider } from "../contexts/AuthContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Dashboard & Responsive Navigation", () => {
  beforeEach(() => {
    localStorage.setItem("intellidocs_access_token", "valid-jwt");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders actual backend statistics and supports sidebar and mobile menu navigation", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/auth/me")) {
        return jsonResponse({
          id: "u-1",
          name: "Grace Hopper",
          email: "grace@example.com",
          created_at: "2026-12-07T00:00:00Z",
        });
      }
      if (url.endsWith("/api/documents")) {
        return jsonResponse({
          items: [
            {
              id: "d-1",
              filename: "Spec.pdf",
              file_type: "pdf",
              file_hash: "h",
              file_size: 1024,
              status: "completed",
              chunk_count: 4,
              created_at: "2026-12-07T00:00:00Z",
            },
          ],
          total: 1,
        });
      }
      if (url.endsWith("/api/conversations")) {
        return jsonResponse({
          items: [
            {
              id: "c-1",
              title: "Architecture review",
              created_at: "2026-12-07T00:00:00Z",
              updated_at: "2026-12-07T00:00:00Z",
            },
            {
              id: "c-2",
              title: "Policy summary",
              created_at: "2026-12-07T00:00:00Z",
              updated_at: "2026-12-07T00:00:00Z",
            },
          ],
          total: 2,
        });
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

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/dashboard"]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText(/welcome, grace hopper/i)).toBeInTheDocument();
    expect(await screen.findByText("1")).toBeInTheDocument();
    expect(await screen.findByText("2")).toBeInTheDocument();
    expect(await screen.findByText("Spec.pdf")).toBeInTheDocument();
    expect(screen.getAllByText("Architecture review").length).toBeGreaterThan(0);

    // Toggle mobile menu button and navigate to Settings
    await user.click(screen.getByRole("button", { name: /open navigation menu/i }));
    await user.click(screen.getByRole("link", { name: /^settings$/i }));
    expect(await screen.findByRole("heading", { level: 1, name: /^settings$/i })).toBeInTheDocument();
    expect(screen.getAllByText("grace@example.com").length).toBeGreaterThanOrEqual(2);
  });

  it("displays dashboard error state when backend requests fail", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/auth/me")) {
        return jsonResponse({
          id: "u-1",
          name: "Grace Hopper",
          email: "grace@example.com",
          created_at: "2026-12-07T00:00:00Z",
        });
      }
      return jsonResponse({ detail: "Database unavailable" }, 503);
    });

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/dashboard"]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(/database unavailable/i);
  });
});
