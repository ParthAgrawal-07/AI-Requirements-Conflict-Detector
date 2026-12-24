import { describe, expect, it, vi } from "vitest";
import type { DocumentRead } from "../src/api/types";
import { DocumentProgressList } from "../src/features/projects/UploadDialog";
import { renderWithProviders, screen } from "./test-utils";

function doc(status: DocumentRead["status"]): DocumentRead {
  return {
    document_id: "d1",
    project_id: "p1",
    filename: "srs.docx",
    format: "docx",
    size_bytes: 10,
    status,
    progress_percent: 0,
    error_message: status === "failed" ? "[storage] The uploaded file could not be found." : null,
    requirement_count: 0,
    import_mode: "proposals",
    stakeholder_group: null,
    uploaded_by: "u1",
    uploaded_at: "2026-12-22T00:00:00Z",
    duplicate_of: null,
  };
}

describe("trying a failed SRS again", () => {
  it("offers it on a failed document and names the file", async () => {
    const onRetry = vi.fn();
    const { user } = renderWithProviders(
      <DocumentProgressList documents={[doc("failed")]} onRetry={onRetry} />,
    );
    await user.click(screen.getByRole("button", { name: "Try srs.docx again" }));
    expect(onRetry).toHaveBeenCalledWith(expect.objectContaining({ document_id: "d1" }));
  });

  it.each(["queued", "processing", "done"] as const)("not while it is %s", (status) => {
    renderWithProviders(<DocumentProgressList documents={[doc(status)]} onRetry={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /again/ })).not.toBeInTheDocument();
  });

  it("not to someone who may not upload", () => {
    renderWithProviders(<DocumentProgressList documents={[doc("failed")]} />);
    expect(screen.queryByRole("button", { name: /again/ })).not.toBeInTheDocument();
  });
});
