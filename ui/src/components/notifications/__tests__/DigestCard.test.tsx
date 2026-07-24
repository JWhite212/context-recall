import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

import { makeWrapper } from "../../../test/queryWrapper";

const mockNavigate = vi.fn();
vi.mock("react-router-dom", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-router-dom")>();
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../../../lib/api", () => ({
  getActionItemsSummary: vi.fn(),
}));

import { DigestCard } from "../DigestCard";
import { getActionItemsSummary } from "../../../lib/api";

describe("DigestCard", () => {
  beforeEach(() => {
    mockNavigate.mockClear();
    vi.mocked(getActionItemsSummary).mockReset();
  });

  it("shows due-today/overdue counts and navigates to action items on click", async () => {
    vi.mocked(getActionItemsSummary).mockResolvedValue({
      due_today: 2,
      overdue: 1,
    });

    render(<DigestCard open />, { wrapper: makeWrapper() });

    const card = await screen.findByRole("button", { name: /2 due today/i });
    expect(card).toHaveTextContent("2 due today");
    expect(card).toHaveTextContent("1 overdue");

    fireEvent.click(card);
    expect(mockNavigate).toHaveBeenCalledWith("/action-items");
  });

  it("renders nothing when both counts are zero", async () => {
    vi.mocked(getActionItemsSummary).mockResolvedValue({
      due_today: 0,
      overdue: 0,
    });

    render(<DigestCard open />, { wrapper: makeWrapper() });

    await waitFor(() => expect(getActionItemsSummary).toHaveBeenCalled());
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("does not fetch when not open", () => {
    render(<DigestCard open={false} />, { wrapper: makeWrapper() });
    expect(getActionItemsSummary).not.toHaveBeenCalled();
  });

  it("defaults missing fields to 0 instead of rendering 'undefined' for a partial API response", async () => {
    vi.mocked(getActionItemsSummary).mockResolvedValue({
      due_today: 3,
    } as unknown as { due_today: number; overdue: number });

    render(<DigestCard open />, { wrapper: makeWrapper() });

    const card = await screen.findByRole("button", { name: /3 due today/i });
    expect(card).toHaveTextContent("3 due today");
    expect(card).toHaveTextContent("0 overdue");
    expect(card).not.toHaveTextContent("undefined");
  });
});
