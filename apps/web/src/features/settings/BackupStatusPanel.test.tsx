import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { BackupStatus } from "@wherehouse/api-client";

import { BackupStatusPanel } from "./SettingsView";

const status = (
  state: "not_configured" | "connected" | "needs_attention",
  last: string | null = null,
) => ({
  scope: "instance" as const,
  overall:
    state === "needs_attention"
      ? ("needs_attention" as const)
      : state === "connected"
        ? ("protected" as const)
        : ("no_backup_configured" as const),
  destinations: [
    {
      kind: "remote" as const,
      provider: "dropbox",
      display_name: "Dropbox",
      state,
      configured: state !== "not_configured",
      needs_attention: state === "needs_attention",
      last_successful_backup_at: last,
      management: "web" as const,
      message: null,
    },
  ],
});

describe("BackupStatusPanel", () => {
  it("shows connected status and aligned backup and management actions", () => {
    const manage = vi.fn();
    render(
      <BackupStatusPanel
        isOwner
        onConnect={vi.fn()}
        onManageConnection={manage}
        onRun={vi.fn()}
        running={false}
        status={status("connected", "2026-09-02T21:14:00Z")}
      />,
    );
    expect(screen.getByText("Dropbox")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toHaveClass("backup-state", "connected");
    expect(screen.getByText(/Last successful backup:/)).toBeInTheDocument();
    const backup = screen.getByRole("button", { name: "Back up now" });
    const manageButton = screen.getByRole("button", { name: "Manage connection" });
    expect(backup).toHaveClass("h-9");
    expect(manageButton).toHaveClass("h-9");
    fireEvent.click(manageButton);
    expect(manage).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: /disconnect|remove|reconnect/i })).toBeNull();
  });

  it("renders disconnected and needs-attention states without secrets", () => {
    const { rerender } = render(
      <BackupStatusPanel
        isOwner
        onConnect={vi.fn()}
        onManageConnection={vi.fn()}
        onRun={vi.fn()}
        running={false}
        status={status("not_configured")}
      />,
    );
    expect(screen.getByText("Not connected")).toBeInTheDocument();
    expect(screen.getByText("Not connected")).toHaveClass("backup-state", "not-connected");
    expect(
      screen.queryByRole("button", { name: "Back up now" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Connect Dropbox" }),
    ).toBeInTheDocument();
    rerender(
      <BackupStatusPanel
        isOwner
        onConnect={vi.fn()}
        onManageConnection={vi.fn()}
        onRun={vi.fn()}
        running={false}
        status={status("needs_attention")}
      />,
    );
    expect(screen.getByText("Needs attention")).toBeInTheDocument();
    expect(screen.getByText("Needs attention")).toHaveClass("backup-state", "needs-attention");
    expect(
      screen.getByRole("button", { name: "Reauthorize Dropbox" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Manage connection" }),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/token|secret/i);
  });

  it("reports used and available space for the local backup filesystem", () => {
    const fixture: BackupStatus = status("connected");
    fixture.destinations.push({
      ...fixture.destinations[0],
      provider: "local",
      kind: "local",
      display_name: "External storage",
      management: "cli",
      capacity: { total_bytes: 2_000_000_000_000, used_bytes: 500_000_000_000, free_bytes: 1_500_000_000_000 },
    });
    render(<BackupStatusPanel isOwner status={fixture} running={false}
      onConnect={vi.fn()} onManageConnection={vi.fn()} onRun={vi.fn()} />);
    expect(screen.getByText("Available")).toBeInTheDocument();
    expect(screen.getByText("500 GB used of 2 TB")).toBeInTheDocument();
    expect(screen.getByText("1.5 TB available")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Storage space used" })).toHaveAttribute("value", "500000000000");
  });

});
