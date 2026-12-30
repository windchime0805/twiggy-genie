export type Profile = {
  city: string;
  diet: "veg" | "jain" | "eggetarian" | "nonveg";
  budget: number;
  allergens: string[];
  address: string;
};

export type Conversation = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  created_at: string;
  response?: ChatResponse;
};

export type Restaurant = {
  restaurant_id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  price_band: number;
  is_open: boolean;
  eta_minutes: number | null;
  image_url?: string | null;
  matching_dishes?: number;
  top_dishes?: Dish[];
};

export type Dish = {
  dish_id: string;
  name: string;
  price: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  rating: number;
  prep_minutes: number;
};

export type Cart = {
  restaurant_id: string | null;
  items: { dish_id: string; name: string; unit_price: number; quantity: number }[];
  total: number;
  warnings: string[];
};

export type ChatResponse = {
  conversation_id: string;
  message: string;
  status: string;
  intent: string | null;
  actions: { tool: string; status: string }[];
  recommendations: Record<string, unknown>[];
  cart: Record<string, unknown> | null;
  confirmation: Record<string, unknown> | null;
  warnings: string[];
  usage: { input_tokens: number | null; output_tokens: number | null; tool_calls: number };
};

export type GenieMode = { mode: "demo" | "gemini" | "unavailable" };

type RequestOptions = Omit<RequestInit, "body"> & { body?: unknown };
const base = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ?? "";

export async function request<T>(path: string, token?: string, options: RequestOptions = {}): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 25_000);
  try {
    const response = await fetch(`${base}${path}`, {
      ...options,
      signal: controller.signal,
      headers: {
        ...(options.body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers,
      },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
    if (response.status === 401) window.dispatchEvent(new Event("twiggy:unauthorized"));
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { detail?: unknown; message?: string } | null;
      const detail = typeof payload?.detail === "string" ? payload.detail : payload?.message;
      throw new Error(detail || `Request failed (${response.status})`);
    }
    if (response.status === 204) return undefined as T;
    return await response.json() as T;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error("That took too long. Please try again.");
    }
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export const api = {
  login: (email: string, password: string) => request<{ token: string }>("/api/auth/login", undefined, {
    method: "POST", body: { email, password },
  }),
  signup: (body: Profile & { email: string; password: string }) => request<{ token: string }>("/api/auth/signup", undefined, {
    method: "POST", body,
  }),
  profile: (token: string) => request<Profile>("/api/profile", token),
  genieMode: (token: string) => request<GenieMode>("/api/genie/mode", token),
  conversations: (token: string) => request<Conversation[]>("/api/genie/conversations", token),
  conversation: (token: string, id: string) => request<Conversation & { messages: ChatMessage[] }>(`/api/genie/conversations/${id}`, token),
  createConversation: (token: string) => request<Conversation>("/api/genie/conversations", token, { method: "POST" }),
  deleteConversation: (token: string, id: string) => request<void>(`/api/genie/conversations/${id}`, token, { method: "DELETE" }),
  chat: (token: string, conversation_id: string, message: string) => request<ChatResponse>("/api/genie/chat", token, {
    method: "POST", body: { conversation_id, message },
  }),
  cart: (token: string) => request<Cart>("/api/cart", token),
  addDish: (token: string, dish_id: string) => request<Cart>("/api/cart/items", token, {
    method: "POST", body: { dish_id, quantity: 1 },
  }),
  setQuantity: (token: string, dish_id: string, quantity: number) => request<Cart>(`/api/cart/items/${dish_id}`, token, {
    method: "PUT", body: { quantity },
  }),
};
