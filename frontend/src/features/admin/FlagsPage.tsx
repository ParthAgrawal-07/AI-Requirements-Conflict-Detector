import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { useAuth } from "../../app/auth";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Loading";
import { useToast } from "../../components/Toast";

interface Flag {
  name: string;
  title: string;
  about: string;
  percent: number;
  shared_out: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

const KEY = ["flags"];
const SHARES = [10, 25, 50, 75];

function stateOf(percent: number): string {
  if (percent === 0) return "Off";
  return percent === 100 ? "On" : `On for ${percent}% of workspaces`;
}

/** Feature switches (ADR-67): a platform administrator turns a feature off, or on for a share of the
 *  workspaces first, without a release. */
export function FlagsPage() {
  const { user } = useAuth();
  const isAdmin = user?.platform_role === "platform_admin";
  const flags = useQuery({ queryKey: KEY, queryFn: () => apiFetch<Flag[]>("/admin/flags"), enabled: isAdmin });

  return (
    <div className="page page-narrow">
      <h1>Feature switches</h1>
      {!isAdmin ? (
        <p>Only a platform administrator can switch features.</p>
      ) : (
        <>
          <p className="page-sub">
            Turn a feature off when it causes trouble, or on for a few workspaces first. A change reaches everyone
            within half a minute; a page that is already open notices when it is reloaded.
          </p>
          {flags.isPending && <Loading />}
          {flags.isError && (
            <p className="form-error" role="alert">
              {flags.error instanceof ApiError ? flags.error.message : "Could not load the switches."}
            </p>
          )}
          {flags.data && (
            <ul className="status-list" aria-label="Feature switches">
              {flags.data.map((flag) => <FlagRow key={flag.name} flag={flag} />)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function FlagRow({ flag }: { flag: Flag }) {
  const [share, setShare] = useState(SHARES.includes(flag.percent) ? flag.percent : SHARES[0]);
  const queryClient = useQueryClient();
  const notify = useToast();
  const change = useMutation({
    mutationFn: (percent: number) => apiFetch<Flag>(`/admin/flags/${flag.name}`, { method: "PUT", json: { percent } }),
    onSuccess: (now) => {
      notify(`${now.title}: ${stateOf(now.percent).toLowerCase()}`, "success");
      queryClient.setQueryData<Flag[]>(KEY, (list) => list?.map((item) => (item.name === now.name ? now : item)));
      void queryClient.invalidateQueries({ queryKey: ["permissions"] });
    },
    onError: (error) => notify(error instanceof ApiError ? error.message : "Could not change it", "error"),
  });
  const set = (percent: number) => change.mutate(percent);

  return (
    <li>
      <strong>{flag.title}</strong>
      <Badge tone={flag.percent === 100 ? "approved" : flag.percent === 0 ? "conflict" : "proposed"}>
        {stateOf(flag.percent)}
      </Badge>
      <span className="muted small">
        {flag.about}
        {flag.updated_at &&
          ` Last changed ${new Date(flag.updated_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}${flag.updated_by ? ` by ${flag.updated_by}` : ""}.`}
      </span>
      <div className="row-actions" role="group" aria-label={flag.title}>
        {flag.percent !== 100 && <Button size="sm" disabled={change.isPending} onClick={() => set(100)}>Turn on</Button>}
        {flag.percent !== 0 && <Button size="sm" disabled={change.isPending} onClick={() => set(0)}>Turn off</Button>}
        {flag.shared_out && (
          <>
            <select
              className="select"
              aria-label={`Share of workspaces for ${flag.title}`}
              value={share}
              onChange={(event) => setShare(Number(event.target.value))}
            >
              {SHARES.map((value) => <option key={value} value={value}>{value}%</option>)}
            </select>
            <Button size="sm" variant="ghost" disabled={change.isPending || share === flag.percent} onClick={() => set(share)}>
              Turn on for this share
            </Button>
          </>
        )}
      </div>
    </li>
  );
}
