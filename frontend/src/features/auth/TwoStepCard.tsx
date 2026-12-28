import { lazy, Suspense, useId, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { useToast } from "../../components/Toast";
import { Field } from "./Field";

const QRCodeSVG = lazy(() => import("qrcode.react").then((module) => ({ default: module.QRCodeSVG })));

interface Status {
  enabled_at: string | null;
  recovery_codes_left: number;
}
interface Setup {
  secret: string;
  uri: string;
}
const KEY = ["two-step"];
const post = <T,>(action: string, json: Record<string, string>) =>
  apiFetch<T>(`/auth/two-step/${action}`, { method: "POST", json });

type Step =
  | { name: "overview" }
  | { name: "password" } // before the key is shown
  | { name: "scan"; setup: Setup }
  | { name: "codes"; codes: string[] }
  | { name: "renew" }
  | { name: "off" };

/** Two-step sign-in in the account (US-19, ADR-55): set it up, new recovery codes, switch it off. */
export function TwoStepCard() {
  const status = useQuery({ queryKey: KEY, queryFn: () => apiFetch<Status>("/auth/two-step") });
  const queryClient = useQueryClient();
  const [step, setStep] = useState<Step>({ name: "overview" });
  const notify = useToast();
  const overview = () => {
    void queryClient.invalidateQueries({ queryKey: KEY });
    void queryClient.invalidateQueries({ queryKey: ["devices"] }); // switching it on signs the others out
    setStep({ name: "overview" });
  };
  const showCodes = ({ recovery_codes }: { recovery_codes: string[] }) =>
    setStep({ name: "codes", codes: recovery_codes });

  let body: ReactNode;
  if (step.name === "password") {
    body = (
      <ProofForm key="password" ask={["password"]} submit="Continue" onCancel={overview}
        send={(proof) => post<Setup>("setup", proof)} onDone={(setup) => setStep({ name: "scan", setup })}>
        <p>First, enter your password.</p>
      </ProofForm>
    );
  } else if (step.name === "scan") {
    body = (
      <ProofForm key="scan" ask={["code"]} submit="Turn on" onCancel={overview}
        send={(proof) => post<{ recovery_codes: string[] }>("confirm", proof)} onDone={showCodes}>
        <p>Scan this with an authenticator app, such as Google Authenticator, Microsoft Authenticator or 1Password. Turning it on signs out your other devices.</p>
        <div className="qr-code">
          <Suspense fallback={null}>
            <QRCodeSVG value={step.setup.uri} size={176} marginSize={4} title="QR code for your authenticator app" />
          </Suspense>
        </div>
        <p>
          Can’t scan it? Type this key into the app: <code className="secret-key">{step.setup.secret.match(/.{1,4}/g)?.join(" ")}</code>
        </p>
      </ProofForm>
    );
  } else if (step.name === "codes") {
    body = <RecoveryCodes codes={step.codes} onDone={overview} />;
  } else if (step.name === "renew") {
    body = (
      <ProofForm key="renew" ask={["password", "code"]} submit="Get new codes" onCancel={overview}
        send={(proof) => post<{ recovery_codes: string[] }>("recovery-codes", proof)} onDone={showCodes}>
        <p>The recovery codes you have now stop working.</p>
      </ProofForm>
    );
  } else if (step.name === "off") {
    body = (
      <ProofForm key="off" ask={["password", "code"]} submit="Turn off" danger onCancel={overview}
        send={(proof) => post<void>("off", proof)}
        onDone={() => {
          notify("Two-step sign-in is off", "success");
          overview();
        }}>
        <p>After this, your password alone is enough to sign in.</p>
      </ProofForm>
    );
  } else if (status.data?.enabled_at) {
    const left = status.data.recovery_codes_left;
    body = (
      <>
        <p>
          On since {new Date(status.data.enabled_at).toLocaleDateString()}. Signing in takes your password and a code from
          your authenticator app.
        </p>
        <p className={left < 3 ? "form-error" : "muted"}>
          {left === 0 ? "No recovery codes left." : `${left} recovery code${left === 1 ? "" : "s"} left.`}
          {left < 3 && " Get new ones, so that a lost phone does not lock you out."}
        </p>
        <div className="button-row">
          <Button onClick={() => setStep({ name: "renew" })}>New recovery codes</Button>
          <Button variant="ghost" onClick={() => setStep({ name: "off" })}>Turn off</Button>
        </div>
      </>
    );
  } else {
    body = (
      <>
        <p>Add a code from your phone to your password, so that a stolen password is not enough to get in.</p>
        <Button onClick={() => setStep({ name: "password" })} disabled={!status.data}>Set up two-step sign-in</Button>
        {status.isError && <LoadError query={status} className="form-error">Could not load this setting.</LoadError>}
      </>
    );
  }
  return (
    <section aria-labelledby="two-step-title" className="card two-step">
      <h2 id="two-step-title">Two-step sign-in</h2>
      {body}
    </section>
  );
}

interface ProofFormProps<Result> {
  ask: ("password" | "code")[];
  submit: string;
  danger?: boolean;
  children: ReactNode;
  send: (proof: Record<string, string>) => Promise<Result>;
  onDone: (result: Result) => void;
  onCancel: () => void;
}

function ProofForm<Result>({ ask, submit, danger, children, send, onDone, onCancel }: ProofFormProps<Result>) {
  const [proof, setProof] = useState<Record<string, string>>({});
  const id = useId();
  const mutation = useMutation({ mutationFn: send, onSuccess: onDone });
  const input = (name: "password" | "code") => ({
    id: `${id}-${name}`,
    className: "input",
    required: true,
    autoFocus: name === ask[0],
    value: proof[name] ?? "",
    onChange: (event: { target: { value: string } }) => setProof({ ...proof, [name]: event.target.value }),
  });
  return (
    <form
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        mutation.mutate(proof);
      }}
    >
      {children}
      {mutation.isError && (
        <p className="form-error" role="alert">
          {mutation.error instanceof ApiError ? mutation.error.message : "That did not work. Try again."}
        </p>
      )}
      {ask.includes("password") && (
        <Field id={`${id}-password`} label="Password">
          <input {...input("password")} type="password" autoComplete="current-password" />
        </Field>
      )}
      {ask.includes("code") && (
        <Field id={`${id}-code`} label="Code from the app" hint={ask.includes("password") ? "Or a recovery code." : undefined}>
          <input {...input("code")} autoComplete="one-time-code" minLength={6} maxLength={32} spellCheck={false} />
        </Field>
      )}
      <div className="button-row">
        <Button type="submit" variant={danger ? "danger" : "primary"} loading={mutation.isPending}>{submit}</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const notify = useToast();
  const text = codes.join("\n");
  const file = `data:text/plain;charset=utf-8,${encodeURIComponent(`CohereSpace recovery codes, one use each\n\n${text}\n`)}`;
  return (
    <div role="status">
      <p>
        <strong>Two-step sign-in is on. Save these recovery codes now, they are not shown again.</strong> Each one signs
        you in once when you don’t have your phone.
      </p>
      <ul className="recovery-codes">
        {codes.map((code) => <li key={code}><code>{code}</code></li>)}
      </ul>
      <div className="button-row">
        <Button
          onClick={() =>
            navigator.clipboard
              .writeText(text)
              .then(() => notify("Recovery codes copied", "success"))
              .catch(() => notify("Copy is not available in this browser", "error"))
          }
        >
          Copy
        </Button>
        <a className="btn btn-secondary" href={file} download="coherespace-recovery-codes.txt">Download</a>
        <Button variant="primary" onClick={onDone}>I have saved them</Button>
      </div>
    </div>
  );
}
