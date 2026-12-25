import { describe, expect, it } from "vitest";
import { resolveApiUrl } from "./api";

const PAGE = "https://demo1234-8080.use.devtunnels.ms/menu";

describe("resolveApiUrl", () => {
  it("resolves a relative data-api-url against the page", () => {
    expect(resolveApiUrl("/", PAGE)).toBe("https://demo1234-8080.use.devtunnels.ms");
    expect(resolveApiUrl("/", "http://localhost:8080/")).toBe("http://localhost:8080");
  });

  it("keeps an absolute URL, without the trailing slash", () => {
    expect(resolveApiUrl("https://api.example.com/", PAGE)).toBe("https://api.example.com");
    expect(resolveApiUrl("http://localhost:8000", PAGE)).toBe("http://localhost:8000");
  });

  it("rejects missing and non-http values", () => {
    expect(resolveApiUrl(undefined, PAGE)).toBe("");
    expect(resolveApiUrl("  ", PAGE)).toBe("");
    expect(resolveApiUrl("javascript:alert(1)", PAGE)).toBe("");
  });
});
