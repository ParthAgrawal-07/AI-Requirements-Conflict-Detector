import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { ApiError, apiFetch } from "../../api/client";
import type { DocumentRead, Project } from "../../api/types";
import { usePermissions } from "../../app/usePermissions";
import { Button } from "../../components/Button";
import { useToast } from "../../components/Toast";
import { rememberLastProject } from "../projects/api";
import type { BriefField, BriefValues } from "./api";

const FILE = "quickcart-sample-srs.docx";
const BRIEF: BriefValues = {
  purpose: "A sample. QuickCart is a made-up grocery delivery service, and its specification disagrees with itself on purpose.",
  scope_in: "Accounts, cart and checkout, delivery, payment records and refunds.",
  scope_out: "Warehouse planning and supplier contracts.",
  actors: ["Customer", "Courier", "Store manager", "Support agent"],
  environment: "A phone app and a website for customers, a tablet in the store.",
};
const CONFIRM: BriefField[] = ["purpose", "scope", "actors", "environment"];

/** A ready-made project (US-24): its context is filled in and a short specification with planted
 *  conflicts is uploaded, so a new team sees findings before it has a file or an AI key. It uses the
 *  same requests as doing it by hand, and is an ordinary project afterwards. */
export function SampleProjectButton({ workspaceId }: { workspaceId: string }) {
  const { can } = usePermissions({ workspaceId });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const notify = useToast();
  const [busy, setBusy] = useState(false);
  if (!can("project.manage")) return null;

  const create = async () => {
    setBusy(true);
    let project: Project | undefined;
    try {
      const file = await fetch(`/samples/${FILE}`);
      if (!file.ok) throw new Error("The sample file did not load.");
      const form = new FormData();
      form.append("file", new File([await file.blob()], FILE));
      form.append("import_mode", "proposals");
      project = await apiFetch<Project>(`/workspaces/${workspaceId}/projects`, {
        method: "POST",
        json: { name: "QuickCart (sample)", description: "A made-up specification to try CohereSpace with." },
      });
      await apiFetch(`/projects/${project.id}/context`, { method: "PUT", json: { fields: BRIEF, confirm: CONFIRM } });
      await apiFetch<DocumentRead>(`/projects/${project.id}/documents`, { method: "POST", form });
    } catch (caught) {
      notify(caught instanceof ApiError ? caught.message : "The sample project could not be made. Try again.", "error");
    } finally {
      setBusy(false);
      void queryClient.invalidateQueries({ queryKey: ["projects", workspaceId] });
    }
    if (project) {
      rememberLastProject(workspaceId, project.id); // even half done, the person can go on by hand
      navigate(`/w/${workspaceId}/p/${project.id}`);
    }
  };

  return <Button loading={busy} onClick={() => void create()}>Try a sample project</Button>;
}
