import { render, screen, waitFor } from "@testing-library/react";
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

describe("Registration, DocumentSelector & Settings", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("registers a new user, scopes chat with DocumentSelector, and signs out from Settings", async () => {
    const user = userEvent.setup();
    let capturedChatBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/auth/register") && method === "POST") {
        return jsonResponse(
          {
            id: "u-new",
            name: "Grace Hopper",
            email: "hopper@example.com",
            created_at: "2026-12-07T00:00:00Z",
          },
          201
        );
      }
      if (url.endsWith("/api/auth/login") && method === "POST") {
        return jsonResponse({
          access_token: "fresh-jwt-token",
          token_type: "bearer",
          expires_in: 1800,
          user: {
            id: "u-new",
            name: "Grace Hopper",
            email: "hopper@example.com",
            created_at: "2026-12-07T00:00:00Z",
          },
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
      if (url.endsWith("/api/documents")) {
        return jsonResponse({
          items: [
            {
              id: "doc-selected-1",
              filename: "Security_Policy.txt",
              file_type: "txt",
              file_hash: "abc",
              file_size: 400,
              status: "completed",
              chunk_count: 1,
              created_at: "2026-12-07T00:00:00Z",
            },
          ],
          total: 1,
        });
      }
      if (url.endsWith("/api/conversations")) {
        return jsonResponse({ items: [], total: 0 });
      }
      if (url.endsWith("/api/chat") && method === "POST") {
        capturedChatBody = JSON.parse(String(init?.body ?? "{}"));
        return jsonResponse({
          conversation_id: "conv-scoped",
          user_message_id: "mu-1",
          assistant_message_id: "ma-1",
          question: "Which MFA is allowed?",
          answer: "FIDO2 hardware keys are required.",
          citations: [
            {
              document_id: "doc-selected-1",
              filename: "Security_Policy.txt",
              page_number: null,
              chunk_id: "doc-selected-1:p1:c0",
              relevant_excerpt: "FIDO2 hardware keys are required.",
            },
          ],
          has_sufficient_context: true,
          retrieved_chunk_count: 1,
          model: "gemini-3.5-flash-lite",
          usage: { input_tokens: 50, output_tokens: 10, total_tokens: 60, estimated_cost_usd: 0.0 },
          created_at: "2026-12-07T00:00:00Z",
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/register"]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    await user.type(screen.getByLabelText(/full name/i), "Grace Hopper");
    await user.type(screen.getByLabelText(/^email$/i), "hopper@example.com");
    await user.type(screen.getByLabelText(/password/i), "StrongPassword123!");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    expect(
      await screen.findByRole("heading", { name: /welcome, grace hopper/i })
    ).toBeInTheDocument();

    // Navigate to Chat and select a specific document via DocumentSelector
    await user.click(screen.getByRole("link", { name: /^chat$/i }));
    const docChipBtn = await screen.findByRole("button", { name: /security_policy\.txt/i });
    await user.click(docChipBtn);

    await user.type(screen.getByLabelText(/ask a question/i), "Which MFA is allowed?");
    await user.click(screen.getByRole("button", { name: /^send$/i }));

    await waitFor(() => {
      expect(capturedChatBody).not.toBeNull();
    });
    expect(capturedChatBody?.["document_ids"]).toEqual(["doc-selected-1"]);

    // Navigate to Settings and verify profile & sign out
    await user.click(screen.getByRole("link", { name: /^settings$/i }));
    expect(await screen.findByRole("heading", { level: 1, name: /^settings$/i })).toBeInTheDocument();
    expect(screen.getAllByText("hopper@example.com").length).toBeGreaterThanOrEqual(2);

    const logoutButtons = screen.getAllByRole("button", { name: /^log out$/i });
    await user.click(logoutButtons[logoutButtons.length - 1]);
    expect(await screen.findByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
  });
});
