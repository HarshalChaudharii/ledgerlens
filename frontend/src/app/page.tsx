import { BackendStatus } from "@/components/backend-status";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-6 py-16">
      <div className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">LedgerLens</h1>
        <p className="text-zinc-600 dark:text-zinc-400">
          Agentic accounts payable intelligence and exception resolution.
        </p>
      </div>
      <BackendStatus />
      <p className="text-sm text-zinc-500">
        Development foundation only. No product features are implemented yet.
      </p>
    </main>
  );
}
