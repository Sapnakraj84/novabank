// Web gateway config. Evaluated at build time, so the API address and gateway secret come from the
// project's environment variables (API_ORIGIN, ORIGIN_SECRET) and never live in git.
//
// /api/* is forwarded to the API project and the browser only ever sees one origin (no CORS).
// The x-origin-secret header proves to the API that the request came through this gateway.
const apiOrigin = process.env.API_ORIGIN; // e.g. https://api.example.com
const secret = process.env.ORIGIN_SECRET;

if (process.env.VERCEL_ENV === "production" && (!apiOrigin || !secret)) {
  throw new Error("API_ORIGIN and ORIGIN_SECRET must be set for production builds");
}

export const config = {
  framework: "vite",
  buildCommand: "npm run build",
  outputDirectory: "dist",
  routes: [
    {
      src: "/api/(.*)",
      dest: `${apiOrigin ?? "http://127.0.0.1:8000"}/api/$1`,
      transforms: [
        { type: "request.headers", op: "set", target: { key: "x-origin-secret" }, args: secret ?? "" },
      ],
    },
  ],
  headers: [
    {
      source: "/(.*)",
      headers: [
        { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "same-origin" },
      ],
    },
  ],
};
