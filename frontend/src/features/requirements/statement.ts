import type { RequirementRead } from "../../api/types";

/** Some imports include the printed ID twice (US-04). Only omit the exact prefix
 *  when the ID is already displayed separately. Keep the stored text intact. */
export function statement({ source_req_id: id, body }: Pick<RequirementRead, "source_req_id" | "body">) {
  if (!id || !body.startsWith(id + ":")) return body;
  return body.slice(id.length + 1).trimStart() || body;
}
