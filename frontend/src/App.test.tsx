import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App";
import { api } from "./api";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    api: {
      login: vi.fn(), signup: vi.fn(), profile: vi.fn(), genieMode: vi.fn(), conversations: vi.fn(), conversation: vi.fn(),
      createConversation: vi.fn(), deleteConversation: vi.fn(), chat: vi.fn(), cart: vi.fn(),
      addDish: vi.fn(), setQuantity: vi.fn(),
    },
  };
});

const cart = { restaurant_id: null, items: [], total: 0, warnings: [] };
const conversation = { id: "chat-1", title: "New conversation", created_at: "2026-01-01", updated_at: "2026-01-01" };
const emptyResponse = { conversation_id: "chat-1", message: "Ready when you are.", status: "completed", intent: null,
  actions: [], recommendations: [], cart: null, confirmation: null, warnings: [], usage: { input_tokens: null, output_tokens: null, tool_calls: 0 } };

afterEach(cleanup);

beforeEach(() => {
  sessionStorage.clear(); vi.clearAllMocks();
  vi.mocked(api.profile).mockResolvedValue({ city: "Bengaluru", diet: "veg", budget: 500, allergens: [], address: "Test road" });
  vi.mocked(api.genieMode).mockResolvedValue({ mode: "demo" });
  vi.mocked(api.conversations).mockResolvedValue([conversation]);
  vi.mocked(api.conversation).mockResolvedValue({ ...conversation, messages: [] });
  vi.mocked(api.cart).mockResolvedValue(cart);
  vi.mocked(api.createConversation).mockResolvedValue(conversation);
});

describe("Twiggy Genie application", () => {
  it("shows login errors without losing the form", async () => {
    vi.mocked(api.login).mockRejectedValue(new Error("Wrong email or password"));
    render(<App />);
    await userEvent.type(screen.getByLabelText("Email address"), "demo@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "incorrect-password");
    await userEvent.click(screen.getByRole("button", { name: /Sign in/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password");
    expect(screen.getByLabelText("Email address")).toHaveValue("demo@example.com");
  });

  it("restores a session, submits a suggested prompt, and renders structured restaurants", async () => {
    vi.mocked(api.login).mockResolvedValue({ token: "local-test-token" });
    vi.mocked(api.chat).mockResolvedValue({ ...emptyResponse, message: "I found a lovely spot.", recommendations: [
      { restaurant_id: "R001", name: "Cedar Kitchen", city: "Bengaluru", cuisine: "Biryani", rating: 4.7,
        price_band: 300, is_open: true, eta_minutes: 24, matching_dishes: 3, top_dishes: [] },
    ] });
    render(<App />);
    await userEvent.type(screen.getByLabelText("Email address"), "demo@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "valid-password");
    await userEvent.click(screen.getByRole("button", { name: /Sign in/ }));
    await screen.findByRole("button", { name: /Find affordable biryani near me/ });
    await userEvent.click(screen.getByRole("button", { name: /Find affordable biryani near me/ }));
    expect(await screen.findByText("Cedar Kitchen")).toBeInTheDocument();
    expect(api.chat).toHaveBeenCalledWith("local-test-token", "chat-1", "Find affordable biryani near me");
  });

  it("requires an explicit action before sending confirmation to Genie", async () => {
    vi.mocked(api.login).mockResolvedValue({ token: "local-test-token" });
    vi.mocked(api.chat)
      .mockResolvedValueOnce({ ...emptyResponse, status: "awaiting_confirmation", message: "Review this order.",
        confirmation: { restaurant_name: "Cedar Kitchen", total: 420, items: [{ name: "Paneer pulao", quantity: 1, unit_price: 420 }], eta_minutes: 25 } })
      .mockResolvedValueOnce({ ...emptyResponse, status: "order_placed", message: "Order placed." });
    render(<App />);
    await userEvent.type(screen.getByLabelText("Email address"), "demo@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "valid-password");
    await userEvent.click(screen.getByRole("button", { name: /Sign in/ }));
    await screen.findByRole("button", { name: /Find affordable biryani near me/ });
    fireEvent.change(screen.getByLabelText("Message Twiggy Genie"), { target: { value: "show preview" } });
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    await screen.findByRole("region", { name: "Order preview" });
    expect(api.chat).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: /Yes, place my order/ }));
    await waitFor(() => expect(api.chat).toHaveBeenLastCalledWith("local-test-token", "chat-1", "yes, place it"));
  });
});
