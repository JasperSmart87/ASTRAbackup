import { createFileRoute } from "@tanstack/react-router";
import { Dashboard } from "@/components/astra/Dashboard";

export const Route = createFileRoute("/")({
  component: Home,
});

function Home() {
  return (
    <div className="h-dvh w-full overflow-hidden">
      <Dashboard />
    </div>
  );
}
