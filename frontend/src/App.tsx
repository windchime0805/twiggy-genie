import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { api, Cart, ChatMessage, ChatResponse, Conversation, Dish, Profile, Restaurant } from "./api";

const suggestions = [
  "Find affordable biryani near me",
  "Show vegetarian restaurants",
  "Suggest dinner within ₹500",
  "Find paneer dishes",
];
const blankProfile: Profile = { city: "Bengaluru", diet: "veg", budget: 500, allergens: [], address: "" };
const currency = (value: unknown) => `₹${Number(value ?? 0).toLocaleString("en-IN")}`;
const messageOf = (error: unknown) => error instanceof Error ? error.message : "Something went wrong. Please try again.";

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("twiggy_token") ?? "");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [genieMode, setGenieMode] = useState<"demo" | "gemini" | "unavailable">("unavailable");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [latest, setLatest] = useState<ChatResponse | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [booting, setBooting] = useState(Boolean(token));
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [toast, setToast] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);

  const logout = () => {
    sessionStorage.removeItem("twiggy_token");
    setToken(""); setProfile(null); setConversations([]); setActiveId(""); setMessages([]); setLatest(null); setCart(null);
  };

  useEffect(() => {
    const unauthorized = () => logout();
    window.addEventListener("twiggy:unauthorized", unauthorized);
    return () => window.removeEventListener("twiggy:unauthorized", unauthorized);
  }, []);

  useEffect(() => {
    if (!token) { setBooting(false); return; }
    let live = true;
    setBooting(true);
    Promise.all([api.profile(token), api.conversations(token), api.cart(token), api.genieMode(token)])
      .then(async ([user, rows, currentCart, mode]) => {
        if (!live) return;
        setProfile(user); setConversations(rows); setCart(currentCart); setGenieMode(mode.mode);
        if (rows.length) {
          const detail = await api.conversation(token, rows[0].id);
          if (live) { setActiveId(rows[0].id); setMessages(detail.messages); }
        } else {
          if (live) { setActiveId(""); setMessages([]); }
        }
      })
      .catch((error: unknown) => { if (live) setToast(messageOf(error)); })
      .finally(() => { if (live) setBooting(false); });
    return () => { live = false; };
  }, [token]);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, latest, busy]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 4200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const acceptToken = async (newToken: string) => {
    sessionStorage.setItem("twiggy_token", newToken);
    setToken(newToken);
  };

  const selectConversation = async (id: string) => {
    if (!token || id === activeId || busy) return;
    setBusy(true); setSidebarOpen(false); setLatest(null);
    try {
      const detail = await api.conversation(token, id);
      setActiveId(id); setMessages(detail.messages);
    } catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const newConversation = async () => {
    if (!token || busy) return;
    setBusy(true);
    try {
      const row = await api.createConversation(token);
      setConversations((current) => [row, ...current]); setActiveId(row.id); setMessages([]); setLatest(null); setSidebarOpen(false);
    } catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const deleteConversation = async (id: string) => {
    if (!token || busy || !window.confirm("Delete this conversation and its history?")) return;
    setBusy(true);
    try {
      await api.deleteConversation(token, id);
      const rest = conversations.filter((item) => item.id !== id);
      setConversations(rest);
      if (activeId === id) {
        if (rest.length) {
          const detail = await api.conversation(token, rest[0].id);
          setActiveId(rest[0].id); setMessages(detail.messages); setLatest(null);
        }
        else { const row = await api.createConversation(token); setConversations([row]); setActiveId(row.id); setMessages([]); setLatest(null); }
      }
    } catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const send = async (raw: string) => {
    const text = raw.trim();
    if (!text || !token || busy) return;
    setToast("");
    const userMessage: ChatMessage = { role: "user", content: text, created_at: new Date().toISOString() };
    setMessages((current) => [...current, userMessage]); setDraft(""); setBusy(true); setLatest(null);
    try {
      let conversationId = activeId;
      if (!conversationId) {
        const created = await api.createConversation(token);
        conversationId = created.id;
        setActiveId(created.id); setConversations((current) => [created, ...current]);
      }
      const result = await api.chat(token, conversationId, text);
      setLatest(result);
      setMessages((current) => [...current, { role: "assistant", content: result.message, created_at: new Date().toISOString() }]);
      const [rows, currentCart] = await Promise.all([api.conversations(token), api.cart(token)]);
      setConversations(rows); setCart(currentCart);
    } catch (error) {
      setToast(messageOf(error));
      setMessages((current) => [...current, { role: "assistant", content: "I couldn’t reach Twiggy Genie just now. Your message is still here; you can try again when the connection is back.", created_at: new Date().toISOString() }]);
    } finally { setBusy(false); }
  };

  const submit = (event: FormEvent) => { event.preventDefault(); void send(draft); };
  const composerKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void send(draft); }
  };

  const addDish = async (dish: Dish) => {
    if (!token || busy) return;
    setBusy(true);
    try { setCart(await api.addDish(token, dish.dish_id)); setToast(`${dish.name} added to your cart`); }
    catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  const quantity = async (dishId: string, next: number) => {
    if (!token || !cart || busy) return;
    setBusy(true);
    try { setCart(await api.setQuantity(token, dishId, next)); }
    catch (error) { setToast(messageOf(error)); }
    finally { setBusy(false); }
  };

  if (!token) return <AuthScreen onToken={acceptToken} />;
  if (booting) return <div className="boot"><span className="brand-mark">t</span><p>Getting your table ready…</p></div>;

  const isConfirmation = latest?.status === "awaiting_confirmation" && latest.confirmation;
  const restaurants = (latest?.recommendations ?? []).filter((item): item is Restaurant => typeof item.restaurant_id === "string");
  const dishes = (latest?.recommendations ?? []).filter((item): item is Dish => typeof item.dish_id === "string");

  return (
    <div className="app-shell">
      {sidebarOpen && <button aria-label="Close sidebar" className="mobile-scrim" onClick={() => setSidebarOpen(false)} />}
      <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`}>
        <div className="side-brand"><span className="brand-mark">t</span><span>Twiggy <b>Genie</b></span></div>
        <button className="new-chat" onClick={() => void newConversation()} disabled={busy}><span>＋</span> New conversation</button>
        <p className="side-label">YOUR CONVERSATIONS</p>
        <nav className="conversation-list" aria-label="Conversations">
          {conversations.map((item) => (
            <div className={`conversation-row ${item.id === activeId ? "active" : ""}`} key={item.id}>
              <button className="conversation-select" onClick={() => void selectConversation(item.id)} title={item.title}>
                <span className="bubble-icon">◌</span><span>{item.title || "New conversation"}</span>
              </button>
              <button className="delete-chat" aria-label={`Delete ${item.title || "conversation"}`} onClick={() => void deleteConversation(item.id)}>×</button>
            </div>
          ))}
          {!conversations.length && <p className="muted side-empty">Your conversations will appear here.</p>}
        </nav>
        <div className="side-note"><span className="note-dot" /> Made for your cravings<br /><small>Your preferences stay yours.</small></div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <button className="menu-toggle" aria-label="Open conversations" onClick={() => setSidebarOpen(true)}>☰</button>
          <div className="mobile-brand"><span className="brand-mark">t</span> Twiggy <b>Genie</b></div>
          <div className="topbar-right">
            {genieMode === "demo" && <span className="provider-badge" aria-label="Local deterministic demo mode">LOCAL DEMO · deterministic</span>}
            {genieMode === "gemini" && <span className="provider-badge provider-live" aria-label="Gemini provider">GEMINI</span>}
            {profile && <span className="location-pill"><span>⌖</span> {profile.city}</span>}
            <button className="avatar" aria-label="Sign out" title="Sign out" onClick={logout}>{profile?.city?.slice(0, 1) ?? "G"}</button>
          </div>
        </header>

        <div className="workspace">
          <section className="chat-column">
            <div className="chat-scroll" ref={scrollRef} aria-live="polite">
              {messages.length === 0 ? <Welcome onPrompt={(prompt) => void send(prompt)} /> : <div className="message-stack">
                {messages.map((message, index) => <Message key={`${message.created_at}-${index}`} message={message} />)}
                {busy && <div className="assistant-row"><div className="assistant-avatar">t</div><div className="thinking"><i /><i /><i /><span>Finding the good stuff</span></div></div>}
              </div>}

              {restaurants.length > 0 && <section className="results-block" aria-label="Restaurant recommendations">
                <div className="result-heading"><span>CURATED FOR YOU</span><b>{restaurants.length} {restaurants.length === 1 ? "place" : "places"}</b></div>
                <div className="restaurant-grid">{restaurants.map((place) => <RestaurantCard key={place.restaurant_id} place={place} onMenu={() => void send(`Show me the menu at ${place.name} (${place.restaurant_id})`)} />)}</div>
              </section>}
              {dishes.length > 0 && <section className="results-block" aria-label="Dish recommendations">
                <div className="result-heading"><span>ON THE MENU</span><b>{dishes.length} delicious picks</b></div>
                <div className="dish-grid">{dishes.map((dish) => <DishCard key={dish.dish_id} dish={dish} onAdd={() => void addDish(dish)} disabled={busy} />)}</div>
              </section>}
              {isConfirmation && <ConfirmationCard confirmation={latest!.confirmation!} busy={busy} onConfirm={() => void send("yes, place it")} onDecline={() => void send("not yet")} />}
              {latest && latest.actions.length > 0 && <div className="tool-caption">{latest.actions.map((action, i) => <span key={`${action.tool}-${i}`} className={action.status === "success" ? "tool-ok" : ""}><span>✓</span> {action.tool.replaceAll("_", " ")}</span>)}</div>}
              {messages.length > 0 && !busy && latest?.status === "completed" && <button className="retry-hint" onClick={() => void send("Can you refine those suggestions?")}>Refine these picks <span>↗</span></button>}
            </div>

            <form className="composer" onSubmit={submit}>
              <textarea aria-label="Message Twiggy Genie" placeholder="Tell me what sounds good…" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={composerKey} maxLength={4000} rows={1} disabled={busy} />
              <div className="composer-bottom"><span><span className="sparkle">✳</span> Genie can help you find, choose, and order.</span>
                <button aria-label="Send message" className="send-button" type="submit" disabled={busy || !draft.trim()}>{busy ? <span className="send-loading">…</span> : "↑"}</button>
              </div>
            </form>
            <p className="fine-print">Orders are simulated. Always review your order before confirming.</p>
          </section>

          <aside className="order-rail" aria-label="Your cart">
            <div className="rail-head"><div><span className="eyebrow">YOUR ORDER</span><h2>Cart <span className="count-badge">{cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0}</span></h2></div><span className="bag-icon">▱</span></div>
            {!cart?.items.length ? <div className="empty-cart"><div className="plate-icon">◉</div><b>Your cart is waiting</b><p>Good things start with a craving. Ask Genie for a recommendation or add a dish you love.</p></div> : <>
              <div className="cart-lines">{cart.items.map((item) => <div className="cart-line" key={item.dish_id}>
                <div className="veg-marker" aria-label="Dietary item">●</div><div className="cart-info"><b>{item.name}</b><span>{currency(item.unit_price)} each</span><div className="quantity-control"><button aria-label={`Remove one ${item.name}`} disabled={busy} onClick={() => void quantity(item.dish_id, item.quantity - 1)}>−</button><span>{item.quantity}</span><button aria-label={`Add one ${item.name}`} disabled={busy} onClick={() => void quantity(item.dish_id, item.quantity + 1)}>＋</button></div></div><strong>{currency(item.unit_price * item.quantity)}</strong>
              </div>)}</div>
              {cart.warnings.map((warning) => <p className="cart-warning" key={warning}>ⓘ {warning}</p>)}
              <div className="cart-total"><span>Subtotal</span><b>{currency(cart.total)}</b></div>
              <button className="checkout-button" disabled={busy} onClick={() => void send("Please show me a fresh order preview for my cart. Do not place an order yet.")}>Review order <span>→</span></button>
              <p className="checkout-note">You’ll review everything before confirming.</p>
            </>}
            <div className="budget-note"><span>✳</span><div><b>Your food, your way</b><p>Genie keeps your dietary preferences in mind.</p></div></div>
            {latest?.status === "order_placed" && <div className="placed-note"><b>Order confirmed</b><p>{latest.message}</p></div>}
          </aside>
        </div>
      </main>
      {toast && <div role="status" className="toast">{toast}<button aria-label="Dismiss notification" onClick={() => setToast("")}>×</button></div>}
    </div>
  );
}

function Welcome({ onPrompt }: { onPrompt: (value: string) => void }) {
  return <div className="welcome">
    <div className="welcome-spark">✳</div><p className="eyebrow">A LITTLE MAGIC, A LOT OF FLAVOUR</p>
    <h1>What sounds<br /><em>good today?</em></h1>
    <p className="welcome-copy">Tell me what you’re craving. I’ll find the right spots and make ordering feel easy.</p>
    <div className="suggestions">{suggestions.map((prompt, index) => <button key={prompt} onClick={() => onPrompt(prompt)}><span>{["◒", "◉", "₹", "✳"][index]}</span>{prompt}<b>↗</b></button>)}</div>
    <div className="welcome-foot"><span>✧</span> Thoughtful picks, made around you</div>
  </div>;
}

function Message({ message }: { message: ChatMessage }) {
  if (message.role === "user") return <div className="user-row"><div className="user-bubble">{message.content}</div></div>;
  return <div className="assistant-row"><div className="assistant-avatar">t</div><div className="assistant-bubble">{message.content}</div></div>;
}

function RestaurantCard({ place, onMenu }: { place: Restaurant; onMenu: () => void }) {
  return <article className="restaurant-card">
    <div className="restaurant-art"><span>{place.cuisine?.slice(0, 1) ?? "F"}</span><i>✳</i><b>{place.is_open ? "OPEN NOW" : "CLOSED"}</b></div>
    <div className="restaurant-body"><div className="restaurant-name"><h3>{place.name}</h3><span>★ {place.rating?.toFixed(1)}</span></div>
      <p>{place.cuisine} <span>·</span> {place.city}</p><div className="restaurant-meta"><span>◷ {place.eta_minutes ? `${place.eta_minutes} min` : "Delivery varies"}</span><span>₹{place.price_band} range</span></div>
      {place.matching_dishes != null && <small>{place.matching_dishes} dishes match your filters</small>}
      {place.top_dishes?.length ? <div className="top-dishes">Try: {place.top_dishes.slice(0, 2).map((dish) => dish.name).join(" · ")}</div> : null}
      <button className="text-action" disabled={!place.is_open} onClick={onMenu}>Explore menu <span>→</span></button>
    </div>
  </article>;
}

function DishCard({ dish, onAdd, disabled }: { dish: Dish; onAdd: () => void; disabled: boolean }) {
  return <article className="dish-card"><div className="dish-top"><span className="dish-symbol">{dish.veg_type === "nonveg" ? "◉" : "✳"}</span><span className="dish-rating">★ {dish.rating?.toFixed(1)}</span></div>
    <h3>{dish.name}</h3><p>{dish.veg_type}{dish.jain_friendly ? " · Jain friendly" : ""}</p><div className="dish-bottom"><b>{currency(dish.price)}</b><button disabled={disabled} onClick={onAdd}>＋ Add</button></div>
  </article>;
}

function ConfirmationCard({ confirmation, busy, onConfirm, onDecline }: { confirmation: Record<string, unknown>; busy: boolean; onConfirm: () => void; onDecline: () => void }) {
  const items = Array.isArray(confirmation.items) ? confirmation.items as { name?: string; quantity?: number; unit_price?: number }[] : [];
  return <section className="confirmation-card" aria-label="Order preview">
    <div className="confirmation-heading"><span>ORDER PREVIEW</span><span className="preview-lock">⌑ PRIVATE & SECURE</span></div>
    <h3>{String(confirmation.restaurant_name ?? "Your order")}</h3>
    {items.map((item, index) => <div className="preview-line" key={`${item.name}-${index}`}><span>{item.quantity} × {item.name}</span><b>{currency((item.quantity ?? 0) * (item.unit_price ?? 0))}</b></div>)}
    <div className="preview-total"><span>Total</span><b>{currency(confirmation.total)}</b></div>
    {typeof confirmation.eta_minutes === "number" && <p className="preview-eta">Estimated delivery · {confirmation.eta_minutes} min</p>}
    {Array.isArray(confirmation.warnings) && confirmation.warnings.map((warning) => <p className="cart-warning" key={String(warning)}>{String(warning)}</p>)}
    <p className="confirm-explain">Nothing is placed until you choose to confirm. Your confirmation is sent securely to Genie.</p>
    <div className="confirm-actions"><button className="confirm-yes" disabled={busy} onClick={onConfirm}>Yes, place my order <span>→</span></button><button className="confirm-no" disabled={busy} onClick={onDecline}>Not yet</button></div>
  </section>;
}

function AuthScreen({ onToken }: { onToken: (token: string) => Promise<void> }) {
  const [register, setRegister] = useState(false);
  const [email, setEmail] = useState(""); const [password, setPassword] = useState("");
  const [profile, setProfile] = useState<Profile>(blankProfile);
  const [loading, setLoading] = useState(false); const [error, setError] = useState("");
  const update = (key: keyof Profile, value: string | number | string[]) => setProfile((current) => ({ ...current, [key]: value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setError(""); setLoading(true);
    try {
      const result = register ? await api.signup({ ...profile, email, password }) : await api.login(email, password);
      await onToken(result.token);
    } catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  };
  return <main className="auth-screen">
    <section className="auth-story"><div className="side-brand"><span className="brand-mark">t</span><span>Twiggy <b>Genie</b></span></div>
      <div className="story-copy"><span className="eyebrow">YOUR NEIGHBOURHOOD, SERVED THOUGHTFULLY</span><h1>Good food<br />finds <em>you.</em></h1><p>A little helper for your next great meal. Tell Genie what you love and let’s find something lovely.</p><div className="story-orbit"><span>✳</span><i>◌</i><b>₹</b></div></div>
      <p className="story-footer">Thoughtful food discovery · Bengaluru and beyond</p>
    </section>
    <section className="auth-form-wrap"><div className="auth-form-card">
      <p className="eyebrow">{register ? "LET’S GET TO KNOW YOU" : "WELCOME BACK"}</p><h2>{register ? "Make yourself at home." : "Your next favourite is close."}</h2><p className="auth-intro">{register ? "Set a few preferences so Genie can make better picks." : "Sign in to pick up right where you left off."}</p>
      <form onSubmit={(event) => void submit(event)}>
        <label>Email address<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" /></label>
        <label>Password<input type="password" autoComplete={register ? "new-password" : "current-password"} required minLength={register ? 8 : undefined} value={password} onChange={(event) => setPassword(event.target.value)} placeholder={register ? "At least 8 characters" : "Your password"} /></label>
        {register && <>
          <div className="form-two"><label>Your city<select value={profile.city} onChange={(event) => update("city", event.target.value)}>{["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"].map((city) => <option key={city}>{city}</option>)}</select></label>
            <label>Food preference<select value={profile.diet} onChange={(event) => update("diet", event.target.value)}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">No restriction</option></select></label></div>
          <div className="form-two"><label>Order budget (₹)<input type="number" min={1} max={100000} required value={profile.budget} onChange={(event) => update("budget", Number(event.target.value))} /></label>
            <label>Allergies <span className="optional">optional</span><input placeholder="e.g. peanut, dairy" value={profile.allergens.join(", ")} onChange={(event) => update("allergens", event.target.value.split(",").map((part) => part.trim()).filter(Boolean))} /></label></div>
          <label>Delivery address<input required minLength={3} maxLength={300} value={profile.address} onChange={(event) => update("address", event.target.value)} placeholder="Area, street and building" /></label>
        </>}
        {error && <p role="alert" className="form-error">{error}</p>}
        <button className="auth-submit" disabled={loading}>{loading ? "One moment…" : register ? "Create my account" : "Sign in"}<span>→</span></button>
      </form>
      <p className="auth-switch">{register ? "Already have an account?" : "New to Twiggy Genie?"} <button onClick={() => { setRegister(!register); setError(""); }}> {register ? "Sign in" : "Create an account"}</button></p>
      <p className="session-note">Your sign-in stays in this browser tab. Your preferences help us keep suggestions relevant.</p>
    </div></section>
  </main>;
}
