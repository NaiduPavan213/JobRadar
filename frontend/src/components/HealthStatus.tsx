import { useEffect, useState } from "react";

import { fetchHealth } from "../lib/api";

type HealthState =
  | { status: "loading" }
  | { status: "connected" }
  | { status: "error"; message: string };

export function HealthStatus() {
  const [health, setHealth] = useState<HealthState>({ status: "loading" });

  useEffect(() => {
    let isMounted = true;

    fetchHealth()
      .then(() => {
        if (isMounted) setHealth({ status: "connected" });
      })
      .catch((error: unknown) => {
        if (!isMounted) return;
        setHealth({
          status: "error",
          message:
            error instanceof Error ? error.message : "Unable to reach the API",
        });
      });

    return () => {
      isMounted = false;
    };
  }, []);

  const connected = health.status === "connected";
  const indicator =
    health.status === "loading"
      ? "bg-amber-400"
      : connected
        ? "bg-emerald-500"
        : "bg-rose-500";

  return (
    <div
      className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm"
      role="status"
      aria-live="polite"
    >
      <span className={`h-2.5 w-2.5 rounded-full ${indicator}`} />
      <div>
        <p className="text-sm font-medium text-slate-800">
          {health.status === "loading"
            ? "Checking API connection..."
            : connected
              ? "API connected"
              : "API unavailable"}
        </p>
        {health.status === "error" && (
          <p className="mt-1 text-xs text-rose-700">{health.message}</p>
        )}
      </div>
    </div>
  );
}
