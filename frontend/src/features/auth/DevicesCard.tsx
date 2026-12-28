import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { useToast } from "../../components/Toast";

interface Device {
  id: string;
  device: string;
  signed_in_at: string;
  last_used_at: string;
  current: boolean;
}
const KEY = ["devices"];
const HOUR = 60 * 60 * 1000;

/** The server hears of a device when it renews its session, so up to an hour late: say no more than that. */
function lastUsed(device: Device, now = Date.now()): string {
  if (device.current) return "Now";
  const at = new Date(device.last_used_at);
  return now - at.getTime() <= HOUR ? "In the last hour" : at.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

/** Where the person is signed in, and signing out from there (US-19, ADR-56). */
export function DevicesCard() {
  const devices = useQuery({ queryKey: KEY, queryFn: () => apiFetch<Device[]>("/auth/sessions") });
  const queryClient = useQueryClient();
  const notify = useToast();
  const signOut = useMutation({
    mutationFn: (device: Device | "others") =>
      device === "others"
        ? apiFetch<void>("/auth/sessions/end-others", { method: "POST" })
        : apiFetch<void>(`/auth/sessions/${device.id}`, { method: "DELETE" }),
    onSuccess: (_, device) =>
      notify(device === "others" ? "Your other devices are signed out" : `${device.device} is signed out`, "success"),
    onError: (error) => notify(error instanceof ApiError ? error.message : "Could not sign it out", "error"),
    onSettled: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });
  const rows = devices.data ?? [];

  return (
    <section aria-labelledby="devices-title" className="card">
      <h2 id="devices-title">Where you are signed in</h2>
      {devices.isError && <LoadError query={devices} className="form-error">Could not load your devices.</LoadError>}
      {rows.length > 0 && (
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Your devices">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Device</th>
                <th scope="col">Signed in</th>
                <th scope="col">Last used</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.device}</td>
                  <td>{new Date(row.signed_in_at).toLocaleDateString([], { dateStyle: "medium" })}</td>
                  <td>{lastUsed(row)}</td>
                  <td className="row-actions">
                    {row.current ? (
                      <span className="muted">This device</span>
                    ) : (
                      <Button
                        size="sm"
                        aria-label={`Sign out ${row.device}, signed in ${new Date(row.signed_in_at).toLocaleDateString()}`}
                        disabled={signOut.isPending}
                        onClick={() => signOut.mutate(row)}
                      >
                        Sign out
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > 1 && (
        <p>
          <Button variant="ghost" disabled={signOut.isPending} onClick={() => signOut.mutate("others")}>
            Sign out all other devices
          </Button>
        </p>
      )}
      <p className="muted">
        Don’t recognise one? Sign it out, and turn on two-step sign-in so that your password alone does not let it back in.
      </p>
    </section>
  );
}
