import { LoadingCard } from "./StatusBanner";

export default function SettingsPanel({
  backendHealth,
  healthLoading,
  onRefreshHealth,
  onBackToChat,
}) {
  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-3xl">
        <h2 className="mb-2 text-2xl font-bold">Settings</h2>
        <p className="mb-8 text-sm text-gray-400">
          Inspect VEYRO AI backend connectivity and active AI provider failover configuration.
        </p>

        <div className="rounded-2xl border border-white/10 bg-[#111827] p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="font-semibold">AI Provider Status</h3>
            <button
              type="button"
              onClick={onRefreshHealth}
              disabled={healthLoading}
              className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-gray-300 hover:bg-white/5 disabled:opacity-50"
            >
              {healthLoading ? "Refreshing..." : "Refresh"}
            </button>
          </div>

          {healthLoading ? (
            <LoadingCard label="Checking backend status..." />
          ) : !backendHealth ? (
            <p className="text-sm text-red-400">
              Unable to reach the VEYRO AI backend.
            </p>
          ) : (
            <div className="space-y-3 text-sm">
              <div className="flex items-center justify-between rounded-xl border border-white/10 bg-[#080b14] p-3">
                <span className="text-gray-400">Primary Provider</span>
                <span className="font-medium capitalize text-blue-400">
                  {backendHealth.primary_provider}
                </span>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-white/10 bg-[#080b14] p-3">
                <span className="text-gray-400">Fallback Provider</span>
                <span className="font-medium capitalize text-gray-200">
                  {backendHealth.fallback_provider || "None"}
                </span>
              </div>

              {backendHealth.providers &&
                Object.entries(backendHealth.providers).map(([name, info]) => (
                  <div
                    key={name}
                    className="flex items-center justify-between rounded-xl border border-white/10 bg-[#080b14] p-3"
                  >
                    <div>
                      <p className="font-medium capitalize text-white">{name}</p>
                      <p className="text-xs text-gray-500">
                        Model: {info.model}
                      </p>
                    </div>
                    <span
                      className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                        info.configured
                          ? "bg-green-500/10 text-green-400"
                          : "bg-yellow-500/10 text-yellow-400"
                      }`}
                    >
                      {info.configured ? "Configured" : "Not configured"}
                    </span>
                  </div>
                ))}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onBackToChat}
          className="mt-8 rounded-xl border border-white/10 px-5 py-3 text-sm text-gray-300 hover:bg-white/5"
        >
          Back to Career Agent
        </button>
      </div>
    </section>
  );
}
