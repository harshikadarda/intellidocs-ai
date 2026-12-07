import { render, screen, waitFor } from "@testing-library/react";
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

describe("AI Chat, Citations & Conversations", () => {
  beforeEach(() => {
    localStorage.setItem("intellidocs_access_token", "valid-jwt");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends chat question, renders answer and expandable citations, switches and deletes conversations", async () => {
    const user = userEvent.setup();
    let conversations = [
      {
        id: "conv-old",
        title: "Previous Thread",
        created_at: "2026-12-06T10:00:00Z",
        updated_at: "2026-12-06T10:00:00Z",
      },
    ];
    let failChat = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/auth/me")) {
        return jsonResponse({
          id: "u-1",
          name: "Ada Lovelace",
          email: "ada@example.com",
          created_at: "2026-12-07T00:00:00Z",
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
          checks: { api: "ok", config: "ok", database: "ok", openai_configured: false },
        });
      }
      if (url.endsWith("/api/documents")) {
        return jsonResponse({
          items: [
            {
              id: "doc-pdf",
              filename: "HR_Policy.pdf",
              file_type: "pdf",
              file_hash: "h1",
              file_size: 1200,
              status: "completed",
              chunk_count: 2,
              created_at: "2026-12-07T00:00:00Z",
            },
          ],
          total: 1,
        });
      }
      if (url.endsWith("/api/conversations") && method === "GET") {
        return jsonResponse({ items: conversations, total: conversations.length });
      }
      if (url.endsWith("/api/conversations/conv-old") && method === "GET") {
        return jsonResponse({
          ...conversations[0],
          messages: [
            {
              id: "m-old-1",
              conversation_id: "conv-old",
              role: "user",
              content: "Old question?",
              sources: [],
              created_at: "2026-12-06T10:00:00Z",
            },
            {
              id: "m-old-2",
              conversation_id: "conv-old",
              role: "assistant",
              content: "Old persisted answer.",
              sources: [],
              created_at: "2026-12-06T10:00:01Z",
            },
          ],
        });
      }
      if (url.endsWith("/api/conversations/conv-new") && method === "GET") {
        return jsonResponse({
          id: "conv-new",
          title: "What is the leave policy?",
          created_at: "2026-12-07T01:00:00Z",
          updated_at: "2026-12-07T01:00:00Z",
          messages: [
            {
              id: "m-u-1",
              conversation_id: "conv-new",
              role: "user",
              content: "What is the leave policy?",
              sources: [],
              created_at: "2026-12-07T01:00:00Z",
            },
            {
              id: "m-a-1",
              conversation_id: "conv-new",
              role: "assistant",
              content: "Employees receive 20 paid days annually [HR_Policy.pdf, p. 2].",
              sources: [
                {
                  document_id: "doc-pdf",
                  filename: "HR_Policy.pdf",
                  page_number: 2,
                  chunk_id: "doc-pdf:p2:c0",
                  relevant_excerpt: "Full-time employees receive 20 paid days annually.",
                },
                {
                  document_id: "doc-txt",
                  filename: "Notes.txt",
                  page_number: null,
                  chunk_id: "doc-txt:p1:c0",
                  relevant_excerpt: "Carryover rules apply.",
                },
              ],
              created_at: "2026-12-07T01:00:01Z",
            },
          ],
        });
      }
      if (url.endsWith("/api/conversations/conv-old") && method === "DELETE") {
        conversations = conversations.filter((c) => c.id !== "conv-old");
        return jsonResponse({ id: "conv-old", deleted: true, message: "Deleted" });
      }
      if (url.endsWith("/api/chat") && method === "POST") {
        if (failChat) {
          return jsonResponse({ detail: "Upstream AI error" }, 502);
        }
        conversations = [
          {
            id: "conv-new",
            title: "What is the leave policy?",
            created_at: "2026-12-07T01:00:00Z",
            updated_at: "2026-12-07T01:00:00Z",
          },
          ...conversations,
        ];
        return jsonResponse({
          conversation_id: "conv-new",
          user_message_id: "m-u-1",
          assistant_message_id: "m-a-1",
          question: "What is the leave policy?",
          answer: "Employees receive 20 paid days annually [HR_Policy.pdf, p. 2].",
          citations: [
            {
              document_id: "doc-pdf",
              filename: "HR_Policy.pdf",
              page_number: 2,
              chunk_id: "doc-pdf:p2:c0",
              relevant_excerpt: "Full-time employees receive 20 paid days annually.",
            },
            {
              document_id: "doc-pdf",
              filename: "HR_Policy.pdf",
              page_number: 2,
              chunk_id: "doc-pdf:p2:c1",
              relevant_excerpt: "Unused leave expires at year end.",
            },
            {
              document_id: "doc-txt",
              filename: "Notes.txt",
              page_number: null,
              chunk_id: "doc-txt:p1:c0",
              relevant_excerpt: "Carryover rules apply.",
            },
          ],
          has_sufficient_context: true,
          retrieved_chunk_count: 2,
          model: "gemini-3.5-flash-lite",
          usage: {
            input_tokens: 100,
            output_tokens: 20,
            total_tokens: 120,
            estimated_cost_usd: 0.0,
          },
          created_at: "2026-12-07T01:00:01Z",
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/chat"]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText(/ask intellidocs ai/i)).toBeInTheDocument();

    const textarea = screen.getByLabelText(/ask a question/i);
    await user.type(textarea, "What is the leave policy?");
    await user.click(screen.getByRole("button", { name: /^send$/i }));

    expect(
      await screen.findByText(
        /employees receive 20 paid days annually \[HR_Policy\.pdf, p\. 2\]/i
      )
    ).toBeInTheDocument();
    // Citations are deduplicated per document and rendered as short links to /documents?doc=<id>
    const pdfLinks = screen.getAllByRole("link", { name: /HR_Policy\.pdf/i });
    expect(pdfLinks).toHaveLength(1);
    expect(pdfLinks[0]).toHaveAttribute("href", "/documents?doc=doc-pdf");
    expect(pdfLinks[0]).toHaveTextContent(/Page 2/);

    const txtLink = screen.getByRole("link", { name: /Notes\.txt/i });
    expect(txtLink).toHaveAttribute("href", "/documents?doc=doc-txt");
    expect(txtLink).toHaveTextContent(/TXT \(No page\)/);
    expect(
      screen.queryByText(/Full-time employees receive 20 paid days annually\./i)
    ).not.toBeInTheDocument();

    // Switch to previous conversation
    await user.click(screen.getByRole("button", { name: /^previous thread/i }));
    expect(await screen.findByText("Old persisted answer.")).toBeInTheDocument();

    // Delete previous conversation
    await user.click(
      screen.getByRole("button", { name: /delete conversation previous thread/i })
    );
    await user.click(screen.getByRole("button", { name: /delete conversation$/i }));
    await waitFor(() => {
      expect(screen.queryByText("Old persisted answer.")).not.toBeInTheDocument();
    });

    // Error state on failed /api/chat
    failChat = true;
    await user.type(screen.getByLabelText(/ask a question/i), "Trigger error");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/upstream ai error/i);
  });
});
