import { useState } from "react";
import { ApiError } from "../../api/client";
import { apiDownload } from "../../api/download";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { useToast } from "../../components/Toast";
import { useOpenItemsCounts } from "./api";

export interface ExcludedBannerProps {
  /** The open-items route: /baselines/{id}/open-items or /projects/{id}/open-items. */
  openItemsPath: string;
  /** The template export route: /baselines/{id}/export or /projects/{id}/export (US-41). */
  exportPath?: string;
  name: string; // file name stem, e.g. "srs-v1.0"
}

const WORDS: Record<string, [string, string]> = {
  proposed_requirements: ["proposed requirement", "proposed requirements"],
  open_findings: ["open finding", "open findings"],
  open_change_requests: ["open change request", "open change requests"],
  open_issues: ["open issue", "open issues"],
};

export const FORMATS = { docx: "Word", pdf: "PDF", md: "Markdown" } as const;

/** What to download, and what each file holds (Pranshu — US-59, FR-102, DR-22): the approved
 *  specification and the unresolved items are always separate documents, and the counts of what the
 *  specification leaves out stand beside its export. */
export function ExcludedBanner({ openItemsPath, exportPath, name }: ExcludedBannerProps) {
  const counts = useOpenItemsCounts(openItemsPath);
  const notify = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const parts = Object.entries(counts.data?.counts ?? {})
    .filter(([, n]) => n > 0)
    .map(([key, n]) => `${n} ${WORDS[key]?.[n === 1 ? 0 : 1] ?? key}`);

  const download = async (path: string, format: string, filename: string) => {
    setBusy(`${path}-${format}`);
    try {
      await apiDownload(path, `${filename}.${format}`, { format });
    } catch (error) {
      notify(error instanceof ApiError ? error.message : "The download failed", "error");
    } finally {
      setBusy(null);
    }
  };

  const buttons = (path: string, stem: string, document: string, formats: readonly ("docx" | "pdf" | "md")[]) => (
    <div className="button-row">
      {formats.map((format) => (
        <Button
          key={format}
          size="sm"
          aria-label={`Download the ${document} as ${FORMATS[format]}`}
          loading={busy === `${path}-${format}`}
          onClick={() => void download(path, format, stem)}
        >
          <Icon name="download" size={14} />
          {FORMATS[format]}
        </Button>
      ))}
    </div>
  );

  return (
    <section className="downloads" aria-label="Downloads">
      {exportPath && (
        <div className="download-row">
          <div>
            <h2 className="mini-title">Approved specification</h2>
            <p className="muted small">Only what is approved or implemented, in the standard SRS template.</p>
          </div>
          {buttons(exportPath, `${name}-template`, "approved specification", ["docx", "pdf", "md"])}
        </div>
      )}
      <div className="download-row">
        <div>
          <h2 className="mini-title">Open items report</h2>
          <p className="muted small">
            {counts.isLoading
              ? "Counting what is still open…"
              : parts.length
                ? `Still open, so not in the specification: ${parts.join(", ")}.`
                : "Nothing is open: the specification is complete."}
          </p>
        </div>
        {buttons(openItemsPath, `${name}-open-items`, "open items report", ["pdf", "md"])}
      </div>
    </section>
  );
}
