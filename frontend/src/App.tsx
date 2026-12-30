import { HealthStatus } from "./components/HealthStatus";

export default function App() {
  return (
    <main className="min-h-screen px-6 py-16 sm:px-10">
      <div className="mx-auto flex max-w-5xl flex-col gap-16">
        <header className="flex items-center gap-3">
          <div
            aria-hidden="true"
            className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-lg font-bold text-white"
          >
            J
          </div>
          <span className="text-lg font-semibold tracking-tight text-slate-900">
            JobRadar
          </span>
        </header>

        <section className="max-w-2xl">
          <p className="text-sm font-semibold uppercase tracking-[0.2em] text-indigo-600">
            Your next opportunity starts here
          </p>
          <h1 className="mt-5 text-5xl font-bold tracking-tight text-slate-950 sm:text-6xl">
            A clearer view of your job search.
          </h1>
          <p className="mt-6 max-w-xl text-lg leading-8 text-slate-600">
            JobRadar is getting ready to help you organize your search and keep
            your next steps in focus.
          </p>
          <div className="mt-10">
            <HealthStatus />
          </div>
        </section>
      </div>
    </main>
  );
}
