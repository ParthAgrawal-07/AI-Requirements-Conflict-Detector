import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { apiDownload } from "../../api/download";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";
import { ExcludedBanner, FORMATS } from "../srs/ExcludedBanner";
import { useBaselines, useFreezeBaseline } from "./api";
import { CompareView } from "./CompareView";

function when(iso: string): string {
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

/** Baselines (US-40): labelled, frozen snapshots of the agreed requirements, and the comparison
 *  of any two ("v1.1" against "v1.0"). Freezing needs ``baseline.manage``. */
export function BaselineList() {
  const { workspaceId = "", projectId = "" } = useParams();
  const { can } = usePermissions({ projectId });
  const notify = useToast();
  const baselines = useBaselines(projectId);
  const freeze = useFreezeBaseline(projectId);
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const compare = useRef<HTMLElement>(null);
  const [base, setBase] = useState<string | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const list = useMemo(() => baselines.data ?? [], [baselines.data]);
  // The list is newest first. Until the person chooses, compare the newest baseline with the one
  // before it, so the usual question ("what changed since last time?") is answered on arrival.
  useEffect(() => {
    if (list.length > 1 && base === null && target === null) {
      setBase(list[1].id);
      setTarget(list[0].id);
    }
  }, [list, base, target]);
  const fail = (error: unknown) => notify(error instanceof ApiError ? error.message : "The download failed", "error");
  const exportBaseline = (id: string, label: string, format: string) =>
    void apiDownload(`/baselines/${id}/export`, `srs-${label}.${format}`, { format }).catch(fail);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!label.trim()) return;
    freeze.mutate(
      { label: label.trim(), note: note.trim() || undefined },
      {
        onSuccess: (created) => {
          notify(`Baseline ${created.label} frozen with ${created.requirement_count} requirements`, "success");
          setLabel("");
          setNote("");
        },
        onError: (error) => notify(error instanceof ApiError ? error.message : "Could not freeze the baseline", "error"),
      },
    );
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Baselines</h1>
          <p className="page-sub">
            Each baseline is a copy of the agreed requirements on one day. It never changes, so you can compare any two.
          </p>
        </div>
        <div className="page-actions">
          <Link className="btn" to={`/w/${workspaceId}/p/${projectId}/traceability`}>Traceability</Link>
          <Link className="btn btn-primary" to={`/w/${workspaceId}/p/${projectId}/baselines/srs`}>
            <Icon name="file" />
            Updated SRS
          </Link>
        </div>
      </header>

      {can("baseline.manage") && (
        <form className="inline-form sheet-form freeze-form" onSubmit={submit} aria-label="Freeze a baseline">
          <label>
            Label
            <input value={label} onChange={(event) => setLabel(event.target.value)} placeholder="v1.1" maxLength={80} required />
          </label>
          <label>
            Note
            <input value={note} onChange={(event) => setNote(event.target.value)} placeholder="Sign-off with the client" />
          </label>
          <Button type="submit" loading={freeze.isPending}>
            Freeze baseline
          </Button>
        </form>
      )}

      {baselines.isLoading && <Loading />}
      {!baselines.isLoading && list.length === 0 && (
        <EmptyState icon="baselines" title="No baselines yet">
          Freeze a baseline to keep a snapshot of the agreed requirements you can compare later.
        </EmptyState>
      )}
      {list.length > 0 && (
        <div className="table-wrap">
          <table className="table baseline-table">
            <thead>
              <tr>
                <th scope="col">Label</th>
                <th scope="col">Requirements</th>
                <th scope="col">Baseline revision</th>
                <th scope="col">Frozen by</th>
                <th scope="col">When</th>
                <th scope="col">Export</th>
                {list.length > 1 && <th scope="col">Compare</th>}
              </tr>
            </thead>
            <tbody>
              {list.map((row, index) => (
                <tr key={row.id}>
                  <td>
                    <strong>{row.label}</strong>
                    {row.note && <div className="muted small">{row.note}</div>}
                  </td>
                  <td>{row.requirement_count}</td>
                  <td>{row.baseline_revision}</td>
                  <td>{row.created_by_name ?? "—"}</td>
                  <td>{when(row.created_at)}</td>
                  <td className="nowrap">
                    {(["docx", "pdf", "md"] as const).map((format) => (
                      <Button key={format} size="sm" variant="ghost" aria-label={`Export ${row.label} as ${format.toUpperCase()}`}
                        onClick={() => exportBaseline(row.id, row.label, format)}>
                        {FORMATS[format]}
                      </Button>
                    ))}
                  </td>
                  {list.length > 1 && (
                    <td>
                      {index < list.length - 1 && (
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`What changed in ${row.label} since ${list[index + 1].label}`}
                          aria-pressed={base === list[index + 1].id && target === row.id}
                          onClick={() => {
                            setBase(list[index + 1].id);
                            setTarget(row.id);
                            compare.current?.scrollIntoView?.({ block: "start" });
                          }}
                        >
                          What changed
                        </Button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {list.length > 1 && (
        <section ref={compare} aria-labelledby="compare-title" className="compare-panel">
          <h2 id="compare-title" className="section-title">Compare two baselines</h2>
          <div className="inline-form">
            <label>
              Older{" "}
              <select value={base ?? ""} onChange={(event) => setBase(event.target.value || null)}>
                <option value="">Choose…</option>
                {list.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.label}
                  </option>
                ))}
              </select>
            </label>
            <Button
              variant="ghost"
              size="sm"
              aria-label="Swap the two baselines" title="Swap the two baselines"
              onClick={() => {
                setBase(target);
                setTarget(base);
              }}
            >
              <Icon name="swap" />
            </Button>
            <label>
              Newer{" "}
              <select value={target ?? ""} onChange={(event) => setTarget(event.target.value || null)}>
                <option value="">Choose…</option>
                {list.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <CompareView base={base} target={target} />
        </section>
      )}

      <section aria-labelledby="download-title" className="download-panel">
        <h2 id="download-title" className="section-title">Download the project as it stands now</h2>
        <ExcludedBanner
          openItemsPath={`/projects/${projectId}/open-items`}
          exportPath={`/projects/${projectId}/export`}
          name="current-baseline"
        />
      </section>
    </div>
  );
}
