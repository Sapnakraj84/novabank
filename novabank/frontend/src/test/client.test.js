import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, session } from "../api/client.js";
import { money } from "../api/format.js";
import { tabsFor } from "../tabs.js";

const res = (status, body) => ({ ok: status < 400, status, json: async () => body });

describe("api client", () => {
  beforeEach(() => session.set(""));

  it("sends bearer token and JSON body", async () => {
    session.set("tok123");
    const f = vi.fn().mockResolvedValue(res(200, { ok: 1 }));
    await api("/transfer", { method: "POST", body: { to: 1002 }, fetchImpl: f });
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/transfer");
    expect(init.headers.Authorization).toBe("Bearer tok123");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"to":1002}');
  });

  it("does not set a JSON content-type for multipart uploads", async () => {
    const f = vi.fn().mockResolvedValue(res(200, {}));
    await api("/uploads", { method: "POST", form: new FormData(), fetchImpl: f });
    expect(f.mock.calls[0][1].headers["Content-Type"]).toBeUndefined();
  });

  it("surfaces backend error messages and codes", async () => {
    const f = vi.fn().mockResolvedValue(res(422, { detail: "Insufficient funds", code: "insufficient_funds" }));
    await expect(api("/transfer", { fetchImpl: f })).rejects.toMatchObject({ message: "Insufficient funds", status: 422, code: "insufficient_funds" });
  });

  it("turns validation arrays into a friendly message", async () => {
    const f = vi.fn().mockResolvedValue(res(422, { detail: [{ loc: ["body", "x"] }] }));
    await expect(api("/x", { fetchImpl: f })).rejects.toThrow(/check the form/i);
  });

  it("explains network failures", async () => {
    const f = vi.fn().mockRejectedValue(new TypeError("fetch failed"));
    const err = await api("/me", { fetchImpl: f }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toMatch(/backend running/i);
  });
});

describe("helpers", () => {
  it("formats money", () => expect(money(12500)).toBe("$12,500.00"));
  it("shows tellers only the transfer desk", () => {
    expect(tabsFor({ role: "teller" })).toEqual([["acct", "Account Transfer"]]);
    expect(tabsFor({ role: "customer" }).map((t) => t[0])).toContain("assistant");
  });
});

import { fraudNotice } from "../api/format.js";

describe("fraud notice", () => {
  it("is null for unflagged transfers", () => expect(fraudNotice(null)).toBeNull());
  it("summarises level and the first reasons", () => {
    const m = fraudNotice({ level: "high", reasons: ["Very large transfer", "First payment to this account", "Round-dollar amount"] });
    expect(m).toContain("HIGH risk");
    expect(m).toContain("Very large transfer; First payment to this account");
    expect(m).not.toContain("Round-dollar");
    expect(m).toMatch(/Dashboard/);
  });
});
