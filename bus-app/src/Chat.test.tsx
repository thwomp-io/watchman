// The Chat tab when the console can't be reached: a plain banner instead of a raw error, the typed
// message kept in the box, a button to send it again, and the "connected again" prompt when it's back.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  pocketState: vi.fn(),
  pocketSend: vi.fn(),
  pocketStop: vi.fn(),
  pocketReset: vi.fn(),
}));
vi.mock("./chatApi", () => api);

import Chat from "./Chat";

const snapshot = {
  online: true, live: "", queued: [],
  status: { state: "idle", model: "claude-test", actor: "field", turns: 1, session_id: "s" },
  entries: [{ seq: 1, ts: "2026-12-19T18:00:00+00:00", role: "summary", text: "The user tracks ACME." }],
};

describe("Chat when the console can't be reached", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("says so, keeps the message, and offers to send it again", async () => {
    api.pocketState.mockResolvedValueOnce(snapshot);
    const { container } = render(<Chat />);
    expect(await screen.findByText("Carried over from the last conversation")).toBeInTheDocument();
    expect(screen.getByText("The user tracks ACME.")).toBeInTheDocument();

    api.pocketSend.mockRejectedValueOnce(new TypeError("Load failed"));
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "is ACME up today?" } });
    await act(async () => { fireEvent.submit(box.closest("form")!); });
    expect(await screen.findByText(/Can't reach the server\./)).toBeInTheDocument();
    expect(screen.getByText(/Your message wasn't sent and is still in the box/)).toBeInTheDocument();
    expect(box).toHaveValue("is ACME up today?");
    expect(screen.queryByText(/Load failed/)).toBeNull();  // no raw transport error
    expect(container.querySelector(".chat-pill")).toHaveTextContent("unreachable");

    // Resend delivers it once the console answers
    api.pocketState.mockResolvedValue(snapshot);
    api.pocketSend.mockResolvedValueOnce({ id: "q1", ts: "t", text: "is ACME up today?" });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Resend" })); });
    await waitFor(() => expect(box).toHaveValue(""));
    expect(api.pocketSend).toHaveBeenLastCalledWith("is ACME up today?");
    await waitFor(() => expect(screen.queryByText(/Can't reach the server/)).toBeNull());
  });

  it("tells the reader when the console is back and the message still needs sending", async () => {
    api.pocketState.mockResolvedValueOnce(snapshot);
    render(<Chat />);
    await screen.findByText("The user tracks ACME.");
    api.pocketSend.mockRejectedValueOnce(new TypeError("Load failed"));
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "still there?" } });
    await act(async () => { fireEvent.submit(box.closest("form")!); });
    await screen.findByText(/Can't reach the server\./);

    // the page's next poll gets an answer (returning to the tab polls at once)
    api.pocketState.mockResolvedValue(snapshot);
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(await screen.findByText("Connected again. Your message wasn't sent.")).toBeInTheDocument();
    api.pocketSend.mockResolvedValueOnce({ id: "q2", ts: "t", text: "still there?" });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send it now" })); });
    await waitFor(() => expect(box).toHaveValue(""));
  });

  it("shows a refusal from the console as an error, not as unreachable", async () => {
    api.pocketState.mockResolvedValue(snapshot);
    const { InvokeError } = await import("./transport");
    api.pocketSend.mockRejectedValueOnce(new InvokeError("message is 9000 characters; the limit is 8000", 400));
    render(<Chat />);
    await screen.findByText("The user tracks ACME.");
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "x" } });
    await act(async () => { fireEvent.submit(box.closest("form")!); });
    expect(await screen.findByText(/the limit is 8000/)).toBeInTheDocument();
    expect(screen.queryByText(/Can't reach the server/)).toBeNull();
    expect(box).toHaveValue("x");
  });
});

describe("Chat across a new conversation", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("keeps a wrap-up's rows on screen poll after poll, and starts over when the conversation changes", async () => {
    const wrapped = {
      online: true, live: "", queued: [],
      status: { state: "idle", model: "claude-test", actor: "field", conversation_id: "c2" },  // no session yet
      entries: [
        { seq: 1, ts: "2026-12-19T18:00:00+00:00", role: "notice", text: "New conversation." },
        { seq: 2, ts: "2026-12-19T18:00:00+00:00", role: "summary", text: "The user tracks ACME." },
      ],
    };
    // after the first read, the poll asks for rows after seq 2 and there are none
    api.pocketState.mockImplementation(async (since: number) => (since === 0 ? wrapped : { ...wrapped, entries: [] }));
    render(<Chat />);
    expect(await screen.findByText("The user tracks ACME.")).toBeInTheDocument();
    for (let i = 0; i < 3; i++) {
      await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    }
    expect(screen.getByText("The user tracks ACME.")).toBeInTheDocument();  // no flicker back to empty

    const next = { ...wrapped, status: { ...wrapped.status, conversation_id: "c3" },
                   entries: [{ seq: 1, ts: "2026-12-19T19:00:00+00:00", role: "notice", text: "Another one." }] };
    api.pocketState.mockImplementation(async (since: number) => (since === 0 ? next : { ...next, entries: [] }));
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(await screen.findByText("Another one.")).toBeInTheDocument();
    expect(screen.queryByText("The user tracks ACME.")).toBeNull();
  });
});
