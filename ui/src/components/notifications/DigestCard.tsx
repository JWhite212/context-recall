import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { getActionItemsSummary } from "../../lib/api";

interface DigestCardProps {
  /** Only fetch (and render) while the containing panel is open. */
  open: boolean;
}

/**
 * Pinned digest card showing due-today / overdue action-item counts.
 * Hidden entirely when there's nothing to surface.
 */
export function DigestCard({ open }: DigestCardProps) {
  const navigate = useNavigate();

  const { data } = useQuery({
    queryKey: ["action-items-summary"],
    queryFn: getActionItemsSummary,
    enabled: open,
    staleTime: 30_000,
  });

  if (!data) return null;

  const dueToday = data.due_today ?? 0;
  const overdue = data.overdue ?? 0;
  if (dueToday === 0 && overdue === 0) return null;

  const handleActivate = () => navigate("/action-items");

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={handleActivate}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          handleActivate();
        }
      }}
      className="mx-4 my-2 px-3 py-2 rounded-lg bg-status-error/10 border border-status-error/30 text-sm text-foreground cursor-pointer hover:bg-status-error/20 transition-colors"
    >
      {dueToday} due today &middot; {overdue} overdue
    </div>
  );
}
