/** Single place that talks to the backend: token handling, JSON/multipart, error normalisation. */
const storage = (() => {
  try { const k = "__t"; sessionStorage.setItem(k, k); sessionStorage.removeItem(k); return sessionStorage; }
  catch { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) }; }
})();
const TOKEN_KEY = "nb_token";

export const session = {
  get: () => storage.getItem(TOKEN_KEY) || "",
  set: (t) => (t ? storage.setItem(TOKEN_KEY, t) : storage.removeItem(TOKEN_KEY)),
  has: () => !!storage.getItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(message, status, code) { super(message); this.status = status; this.code = code; }
}

export async function api(path, { method = "GET", body, form, fetchImpl = fetch } = {}) {
  const headers = {};
  if (session.get()) headers.Authorization = "Bearer " + session.get();
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try { res = await fetchImpl("/api" + path, { method, headers, body: payload }); }
  catch { throw new ApiError("Cannot reach the server. Is the backend running?", 0, "network"); }
  let data = null;
  try { data = await res.json(); } catch { /* no body */ }
  if (!res.ok) {
    const d = data?.detail;
    const msg = typeof d === "string" ? d : Array.isArray(d) ? "Please check the form fields and try again." : "Request failed";
    throw new ApiError(msg, res.status, data?.code);
  }
  return data;
}
