import { describe, expect, it } from "vitest";
import { resolveApiBaseUrl } from "../src/api/client";

describe("where the API lives", () => {
  const origin = "https://staging.example.com";

  it("uses the configured address when there is one", () => {
    expect(resolveApiBaseUrl("https://api.example.com", true, origin)).toBe("https://api.example.com");
  });

  // One image serves staging and production, so the address cannot be compiled in.
  it.each([undefined, ""])("a production build with %j calls the origin that served it", (value) => {
    expect(resolveApiBaseUrl(value, true, origin)).toBe(origin);
  });

  it("the dev server falls back to the local API", () => {
    expect(resolveApiBaseUrl(undefined, false, origin)).toBe("http://localhost:8000");
  });
});
