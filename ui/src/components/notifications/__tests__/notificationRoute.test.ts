import { describe, it, expect } from "vitest";
import { routeFor } from "../notificationRoute";

describe("routeFor", () => {
  it("maps meeting to the meeting detail", () => {
    expect(
      routeFor({ reference_type: "meeting", reference_id: "m1" } as any),
    ).toBe("/meetings/m1");
  });
  it("maps action_item to the list", () => {
    expect(
      routeFor({ reference_type: "action_item", reference_id: "a1" } as any),
    ).toBe("/action-items");
  });
  it("maps prep to calendar", () => {
    expect(
      routeFor({ reference_type: "prep", reference_id: "u1" } as any),
    ).toBe("/calendar");
  });
  it("returns null for unknown / missing", () => {
    expect(
      routeFor({ reference_type: null, reference_id: null } as any),
    ).toBeNull();
    expect(
      routeFor({ reference_type: "meeting", reference_id: null } as any),
    ).toBeNull();
  });
});
