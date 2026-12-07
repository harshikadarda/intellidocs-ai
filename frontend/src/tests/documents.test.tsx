import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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

describe("Document Management Page", () => {
  beforeEach(() => {
    localStorage.setItem("intellidocs_access_token", "valid-jwt");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("validates unsupported files, uploads valid files, handles upload errors, and deletes documents", async () => {
    const user = userEvent.setup();
    let docs = [
      {
        id: "doc-1",
        filename: "HR_Policy.pdf",
        file_type: "pdf",
        file_hash: "abc",
        file_size: 2048,
        status: "completed",
        chunk_count: 3,
        created_at: "2026-12-07T00:00:00Z",
      },
    ];
    let failNextUpload = false;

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
          checks: {
            api: "ok",
            config: "ok",
            database: "ok",
            openai_configured: false,
          },
        });
      }
      if (url.endsWith("/api/documents") && method === "GET") {
        return jsonResponse({ items: docs, total: docs.length });
      }
      if (url.endsWith("/api/conversations")) {
        return jsonResponse({ items: [], total: 0 });
      }
      if (url.endsWith("/api/documents/upload") && method === "POST") {
        if (failNextUpload) {
          return jsonResponse({ detail: "Corrupted PDF content" }, 422);
        }
        const created = {
          id: "doc-2",
          filename: "Notes.txt",
          file_type: "txt",
          file_hash: "def",
          file_size: 512,
          status: "completed",
          chunk_count: 1,
          created_at: "2026-12-07T00:05:00Z",
          duplicate: false,
          message: "Uploaded",
        };
        docs = [created, ...docs];
        return jsonResponse(created, 201);
      }
      if (url.endsWith("/api/documents/doc-1") && method === "DELETE") {
        docs = docs.filter((d) => d.id !== "doc-1");
        return jsonResponse({ id: "doc-1", deleted: true, message: "Deleted" });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={["/documents"]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText("HR_Policy.pdf")).toBeInTheDocument();

    const fileInput = document.getElementById("document-file-input") as HTMLInputElement;

    // 1. Invalid extension rejected client-side
    const badFile = new File(["binary"], "malware.exe", {
      type: "application/octet-stream",
    });
    fireEvent.change(fileInput, { target: { files: [badFile] } });
    expect(await screen.findByRole("alert")).toHaveTextContent(/unsupported file type/i);

    // 2. Valid TXT upload succeeds
    const goodFile = new File(["Annual leave policy."], "Notes.txt", {
      type: "text/plain",
    });
    fireEvent.change(fileInput, { target: { files: [goodFile] } });
    expect(await screen.findByText("Notes.txt")).toBeInTheDocument();

    // 3. Backend upload error is displayed cleanly
    failNextUpload = true;
    const brokenPdf = new File(["%PDF-broken"], "Broken.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(fileInput, { target: { files: [brokenPdf] } });
    expect(await screen.findByRole("alert")).toHaveTextContent(/corrupted pdf content/i);

    // 4. Delete confirmation modal deletes HR_Policy.pdf
    const deleteButtons = screen.getAllByRole("button", { name: /^delete$/i });
    await user.click(deleteButtons[1]);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /delete document/i }));

    await waitFor(() => {
      expect(screen.queryByText("HR_Policy.pdf")).not.toBeInTheDocument();
    });
  });
});
